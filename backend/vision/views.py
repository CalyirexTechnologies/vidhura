"""CCTV table visits: cameras and their zone → table mapping, the live frame, visits, service timings and
which tables the camera sees occupied. Same permissions and audiences as the Cameras screen (floor.cameras.*)."""

from datetime import date

from django.db import transaction
from django.http import Http404, HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, query_location, scope_to_locations

from . import frigate, services
from .models import FrigateCamera, FrigateZone, TableVisit

VIEW, MANAGE, TEAM = "floor.cameras.view", "floor.cameras.manage", "floor.cameras.team"
READ = (VIEW, TEAM, MANAGE)
NOTES = ("no_table: the zone isn't mapped to a table; no_order: no bill on that table during the visit; no_kot: the "
         "bill had no kitchen ticket; not_ready: the kitchen hasn't marked it ready; not_paid: not paid yet; "
         "still_seated: the party hasn't left; paid_after_left: paid after leaving the table (e.g. at the counter)")


def _cameras(request):
    return scope_to_locations(request, services.visible(request.perms, FrigateCamera.objects.select_related("location")))


class ZoneSerializer(serializers.ModelSerializer):
    resource_name = serializers.CharField(source="resource.name", read_only=True, default="")

    class Meta:
        model = FrigateZone
        fields = ["zone", "resource", "resource_name"]


class FrigateCameraSerializer(serializers.ModelSerializer):
    location_name = serializers.CharField(source="location.name", read_only=True)
    zones = ZoneSerializer(many=True, read_only=True, help_text="Camera zone → table")
    online = serializers.SerializerMethodField(help_text="The CCTV analytics device answered in the last 3 minutes")

    class Meta:
        model = FrigateCamera
        fields = ["id", "location", "location_name", "name", "frigate_camera", "cctv_camera", "is_trial", "audience",
                  "guest_min_s", "join_gap_s", "approach_min_s", "settle_s", "is_active", "zones", "online",
                  "last_poll_at", "last_ok_at", "last_error", "frigate_version", "camera_fps", "detect_enabled",
                  "known_zones"]
        read_only_fields = ["id", "last_poll_at", "last_ok_at", "last_error", "frigate_version", "camera_fps",
                            "detect_enabled", "known_zones"]

    def get_online(self, cam) -> bool:
        return services.is_online(cam)

    def validate(self, attrs):
        loc = attrs.get("location") or getattr(self.instance, "location", None)
        cctv = attrs.get("cctv_camera")
        if cctv is not None and loc is not None and cctv.location_id != loc.id:
            raise ValidationError({"cctv_camera": "That camera is at another outlet."})
        return attrs


class ZoneIn(serializers.Serializer):
    zone = serializers.RegexField(r"^[A-Za-z0-9_-]{1,64}$", help_text="The zone's name on the CCTV analytics device, e.g. 'table'")
    resource = serializers.UUIDField(required=False, allow_null=True, help_text="The table it watches (empty: none)")


class ZonesIn(serializers.Serializer):
    zones = ZoneIn(many=True, help_text="The whole mapping; zones left out are removed")


class OrderBrief(serializers.Serializer):
    id = serializers.UUIDField()
    bill_number = serializers.CharField()
    status = serializers.CharField()
    created_at = serializers.DateTimeField()
    paid_at = serializers.DateTimeField(allow_null=True)
    total_paise = serializers.IntegerField()
    orders = serializers.IntegerField(help_text="Bills on the table during the visit")


class PosTimings(serializers.Serializer):
    order = OrderBrief(allow_null=True, help_text="The first bill made on the table after the party sat")
    sat_to_order_s = serializers.IntegerField(allow_null=True, help_text="Seconds from sitting to the order")
    sat_to_order_note = serializers.CharField(help_text="Why it's empty (" + NOTES + ")")
    food_ready_at = serializers.DateTimeField(allow_null=True)
    order_to_food_s = serializers.IntegerField(allow_null=True, help_text="Seconds from the order to the kitchen "
                                                                          "marking it ready")
    order_to_food_note = serializers.CharField()
    bill_at = serializers.DateTimeField(allow_null=True, help_text="When the bill was paid (no print time is "
                                                                   "recorded on bills)")
    bill_to_left_s = serializers.IntegerField(allow_null=True, help_text="Seconds from the bill to leaving the "
                                                                         "table (negative: paid after leaving)")
    bill_to_left_note = serializers.CharField()


class VisitSerializer(serializers.ModelSerializer):
    camera_name = serializers.CharField(source="camera.name", read_only=True)
    resource_name = serializers.CharField(source="resource.name", read_only=True, default="")
    seated = serializers.SerializerMethodField(help_text="Still at the table")
    seated_s = serializers.SerializerMethodField(help_text="Seconds at the table so far (or in all, once they left)")
    first_approach_s = serializers.SerializerMethodField(help_text="Seconds from sitting to the first staff approach")
    pos = serializers.SerializerMethodField(help_text="Service timings from the table's bills")

    class Meta:
        model = TableVisit
        fields = ["id", "camera", "camera_name", "zone", "resource", "resource_name", "started_at", "ended_at",
                  "seated", "seated_s", "party_size", "approaches", "first_approach_at", "first_approach_s",
                  "turnaround_s", "is_trial", "pos"]

    def get_seated(self, v) -> bool:
        return v.ended_at is None

    def get_seated_s(self, v) -> int:
        return int(((v.ended_at or timezone.now()) - v.started_at).total_seconds())

    def get_first_approach_s(self, v) -> int | None:
        return int((v.first_approach_at - v.started_at).total_seconds()) if v.first_approach_at else None

    @extend_schema_field(PosTimings)
    def get_pos(self, v):
        timings = self.context.get("timings")
        if timings is None:
            timings = self.context["timings"] = services.pos_timings([v])
        return PosTimings(timings.get(v.pk) or services.pos_timings([v])[v.pk]).data


class SummaryOut(serializers.Serializer):
    date = serializers.DateField()
    trial = serializers.CharField(help_text="Which cameras: exclude (real only), include (both) or only (trial)")
    visits = serializers.IntegerField()
    seated_now = serializers.IntegerField()
    tables = serializers.IntegerField()
    trial_visits_left_out = serializers.IntegerField(help_text="Trial-camera visits today not in these averages")
    avg_sat_to_order_s = serializers.IntegerField(allow_null=True)
    n_sat_to_order_s = serializers.IntegerField()
    avg_order_to_food_s = serializers.IntegerField(allow_null=True)
    n_order_to_food_s = serializers.IntegerField()
    avg_bill_to_left_s = serializers.IntegerField(allow_null=True)
    n_bill_to_left_s = serializers.IntegerField()
    avg_turnaround_s = serializers.IntegerField(allow_null=True, help_text="Table free between parties (turnover)")
    n_turnaround_s = serializers.IntegerField()
    avg_seated_s = serializers.IntegerField(allow_null=True)
    n_seated_s = serializers.IntegerField()
    avg_first_approach_s = serializers.IntegerField(allow_null=True)
    n_first_approach_s = serializers.IntegerField()
    avg_party_size = serializers.FloatField(allow_null=True)
    n_party_size = serializers.IntegerField()
    said = serializers.CharField(help_text="The same in one plain sentence")


class OccupancyOut(serializers.Serializer):
    resource = serializers.UUIDField()
    resource_name = serializers.CharField()
    location = serializers.UUIDField()
    camera = serializers.UUIDField()
    camera_name = serializers.CharField()
    zone = serializers.CharField()
    is_trial = serializers.BooleanField()
    online = serializers.BooleanField()
    detect_enabled = serializers.BooleanField(allow_null=True)
    occupancy = serializers.ChoiceField(["occupied", "free", "unknown"])
    since = serializers.DateTimeField(allow_null=True, help_text="Sat at (occupied) or the last party left (free)")
    seconds = serializers.IntegerField(allow_null=True, help_text="Seconds occupied, or free, so far")
    people = serializers.IntegerField(help_text="Most people at the table at once in this visit")
    visit = serializers.UUIDField(allow_null=True)


def _day(request) -> date:
    raw = request.query_params.get("date") or ""
    if not raw or raw == "today":
        return timezone.localdate()
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({"date": "Give a date as YYYY-MM-DD, or 'today'."}) from None


def _trial(request, default: str) -> str:
    raw = (request.query_params.get("trial") or default).lower()
    if raw in ("true", "yes", "1", "on"):
        return "include"
    if raw in ("false", "no", "0", "off"):
        return "exclude"
    if raw not in services.TRIAL_CHOICES:
        raise ValidationError({"trial": "exclude, include or only"})
    return raw


TRIAL_PARAM = OpenApiParameter("trial", str, enum=services.TRIAL_CHOICES,
                               description="Trial cameras (e.g. the owner's own porch while testing): exclude (real "
                                           "cameras only), include, or only")
DATE_PARAM = OpenApiParameter("date", OpenApiTypes.DATE, description="The day (default today)")
LOCATION_PARAM = OpenApiParameter("location", str, description="Outlet id, or 'this'")
RESOURCE_PARAM = OpenApiParameter("resource", OpenApiTypes.UUID, description="Only this table")
CAMERA_PARAM = OpenApiParameter("camera", OpenApiTypes.UUID, description="Only this camera")


class FrigateCameraViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                           mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """CCTV cameras analysed by the on-site CCTV analytics device, and the table each zone watches."""

    perms = {"read": READ, "write": MANAGE, "zones": MANAGE}
    pin_allowed = True
    serializer_class = FrigateCameraSerializer
    pagination_class = None
    http_method_names = ["get", "post", "patch", "put", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return FrigateCamera.all_objects.none()
        return _cameras(self.request).prefetch_related("zones__resource")

    @extend_schema(summary="List live CCTV cameras")
    def list(self, request, *args, **kwargs):
        """Live CCTV cameras analysed on site: name, outlet, whether it's a trial camera, whether the analytics device is online and
        detecting people, its frames per second, and which table each zone watches."""
        return super().list(request, *args, **kwargs)

    @extend_schema(summary="Show one live CCTV camera")
    def retrieve(self, request, *args, **kwargs):
        """One CCTV camera analysed on site, with its zone → table mapping and status."""
        return super().retrieve(request, *args, **kwargs)

    def perform_create(self, serializer):
        if not location_in_scope(self.request, serializer.validated_data["location"].id):
            raise PermissionDenied("That location is not yours.")
        serializer.save()

    @transaction.atomic
    def perform_update(self, serializer):
        loc = serializer.validated_data.get("location")
        if loc is not None and not location_in_scope(self.request, loc.id):
            raise PermissionDenied("That location is not yours.")
        cam = serializer.save()
        TableVisit.objects.filter(camera=cam).exclude(is_trial=cam.is_trial).update(is_trial=cam.is_trial)

    @extend_schema(summary="Set which table each CCTV zone watches", request=ZonesIn, responses=FrigateCameraSerializer)
    @action(detail=True, methods=["put"])
    @transaction.atomic
    def zones(self, request, pk=None):
        """Replace the camera's zone → table mapping, e.g. zone 'table' → Table 3. Today's visits in a zone move to its
        new table. The table's own status is never changed by the camera."""
        from resources.models import Resource

        cam = self.get_object()
        body = ZonesIn(data=request.data)
        body.is_valid(raise_exception=True)
        wanted = {}
        for z in body.validated_data["zones"]:
            res = z.get("resource")
            if res is not None and not Resource.objects.filter(id=res, location_id=cam.location_id).exists():
                raise ValidationError({"zones": f"No table with id {res} at {cam.location.name}."})
            wanted[z["zone"]] = res
        FrigateZone.objects.filter(camera=cam).exclude(zone__in=list(wanted)).delete()
        start, _ = services.day_bounds(timezone.localdate())
        for zone, res in wanted.items():
            FrigateZone.objects.update_or_create(camera=cam, zone=zone, defaults={"resource_id": res})
            TableVisit.objects.filter(camera=cam, zone=zone, started_at__gte=start).update(resource_id=res)
        cam = self.get_queryset().get(pk=cam.pk)
        return Response(FrigateCameraSerializer(cam, context={"request": request}).data)


class JPEGRenderer(BaseRenderer):
    media_type = "image/jpeg"
    format = "jpg"
    charset = None
    render_style = "binary"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if isinstance(data, bytes | bytearray):
            return data
        import json

        return json.dumps(data, default=str).encode()


class FrameView(AppViewMixin, APIView):
    """The camera's live frame through the app (the recorder's address never reaches the browser)."""

    perms = {"read": READ}
    pin_allowed = True
    renderer_classes = [JSONRenderer, JPEGRenderer]

    @extend_schema(
        summary="Live frame from a CCTV camera", operation_id="vision_cameras_frame_retrieve",
        parameters=[OpenApiParameter("h", int, enum=list(frigate.FRAME_HEIGHTS), description="Height in px (480)")],
        responses={(200, "image/jpeg"): OpenApiTypes.BINARY,
                   503: OpenApiResponse(description="The CCTV analytics device can't be reached")})
    def get(self, request, pk):
        """The latest JPEG frame from the camera, with the camera's own time stamp burnt in. Not stored anywhere."""
        cam = _cameras(request).filter(pk=pk).first()
        if cam is None:
            raise Http404
        try:
            h = int(request.query_params.get("h") or 480)
        except ValueError:
            h = 480
        try:
            body = frigate.latest_frame(cam.frigate_camera, h)
        except frigate.FrigateUnavailable:
            return Response({"detail": "The camera's recorder can't be reached right now.", "code": "offline"},
                            status=503)
        resp = HttpResponse(body, content_type="image/jpeg")
        resp["Cache-Control"] = "no-store, private"
        resp["X-Frame-Fetched-At"] = timezone.now().isoformat()
        return resp


class VisitViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Table visits seen by live CCTV: when a party sat, how many, first staff approach, when they
    left, and the service timings from that table's bills."""

    perms = {"read": READ}
    pin_allowed = True
    serializer_class = VisitSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return TableVisit.all_objects.none()
        return TableVisit.objects.filter(camera__in=_cameras(self.request)).select_related("camera", "resource")

    @extend_schema(summary="Table visits seen by the CCTV camera (sat, party size, first approach, left, timings)",
                   parameters=[DATE_PARAM, RESOURCE_PARAM, CAMERA_PARAM, LOCATION_PARAM,
                               OpenApiParameter("trial", str, enum=services.TRIAL_CHOICES,
                                                description="Trial cameras: include (default here), exclude or only")])
    def list(self, request, *args, **kwargs):
        """Table visits the CCTV camera saw on a day, newest first: the table, when the party sat and left (or still
        seated), how many people, staff approaches and the first one, how long the table stood free before, and from
        the table's bills: sat → order, order → food ready, bill → left ('not recorded' when the step isn't there).
        Answers 'how long has table 3 been occupied' and 'who is at table 3' (counts only, nobody is identified)."""
        qs = self.get_queryset()
        p = request.query_params
        start, end = services.day_bounds(_day(request))
        qs = services.trial_filter(qs.filter(started_at__gte=start, started_at__lt=end), _trial(request, "include"))
        if p.get("resource"):
            qs = qs.filter(resource_id=p["resource"])
        if p.get("camera"):
            qs = qs.filter(camera_id=p["camera"])
        if loc := query_location(request):
            qs = qs.filter(camera__location_id=loc)
        visits = list(qs[:200])
        ctx = {"request": request, "timings": services.pos_timings(visits)}
        return Response(VisitSerializer(visits, many=True, context=ctx).data)


class TimingsView(AppViewMixin, APIView):
    """Service timings for a day from CCTV table visits and the bills on those tables."""

    perms = {"read": READ}
    pin_allowed = True

    @extend_schema(summary="Service timings today: sat → order, order → food, bill → left, table turnover",
                   parameters=[DATE_PARAM, LOCATION_PARAM, RESOURCE_PARAM, CAMERA_PARAM, TRIAL_PARAM],
                   responses=SummaryOut)
    def get(self, request):
        """How fast tables are turning and how quick service is, from the CCTV camera's table visits and the bills on
        those tables: average time from sitting to ordering, order to food ready, bill to leaving, how long tables
        stand free between parties (turnover), time to the first staff approach, average party size and how many
        visits. Real cameras only unless trial=include (a trial camera is e.g. the owner's porch while testing)."""
        qs = TableVisit.objects.filter(camera__in=_cameras(request))
        p = request.query_params
        if p.get("resource"):
            qs = qs.filter(resource_id=p["resource"])
        if p.get("camera"):
            qs = qs.filter(camera_id=p["camera"])
        if loc := query_location(request):
            qs = qs.filter(camera__location_id=loc)
        return Response(services.summary(qs, _day(request), _trial(request, "exclude")))


class OccupancyView(AppViewMixin, APIView):
    """Which tables the CCTV camera sees occupied now. Read-only: it never changes a table's status."""

    perms = {"read": READ}
    pin_allowed = True

    @extend_schema(summary="Tables the CCTV camera sees occupied or free right now, and for how long",
                   parameters=[LOCATION_PARAM], responses=OccupancyOut(many=True))
    def get(self, request):
        """Each table a CCTV camera watches: occupied (since when, how many people) or free (since the last party
        left), or unknown when the camera isn't detecting. Answers 'how long has table 3 been occupied'. The
        table's own status on the floor board is never changed by the camera."""
        cams = _cameras(request).filter(is_active=True)
        if loc := query_location(request):
            cams = cams.filter(location_id=loc)
        return Response(services.occupancy(cams))
