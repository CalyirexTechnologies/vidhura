from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, scope_to_locations
from metering.credits import InsufficientCredits

from . import services
from .models import MAX_INTERVAL_SEC, MIN_INTERVAL_SEC, TEST_INTERVAL_SEC, Alert, Camera, Check

VIEW, MANAGE, TEAM = "floor.cameras.view", "floor.cameras.manage", "floor.cameras.team"
VIDEO_TYPES = {"video/mp4", "video/webm"}
MAX_VIDEO_BYTES = 200 * 1024 * 1024
TEST_CHOICES = ["exclude", "include", "only"]


class DressCodeSerializer(serializers.Serializer):
    gloves = serializers.BooleanField(required=False, help_text="Gloves on whenever someone handles food")
    uniform = serializers.CharField(required=False, allow_blank=True, max_length=120,
                                    help_text="What staff wear, e.g. 'black apron and black cap' (empty: no rule)")
    hair_covered = serializers.BooleanField(required=False, help_text="Hair covered with a cap or hairnet")
    mask = serializers.BooleanField(required=False, help_text="A mask over nose and mouth")
    no_jewellery = serializers.BooleanField(required=False, help_text="No jewellery or watches while preparing food")


class CameraSerializer(serializers.ModelSerializer):
    location_name = serializers.CharField(source="location.name", read_only=True)
    dress_code = DressCodeSerializer(required=False, help_text="Dress-code and hygiene rules the AI checks")
    is_test = serializers.BooleanField(read_only=True, help_text="A test feed: kept apart from real alerts")
    has_test_video = serializers.SerializerMethodField(help_text="A test video is uploaded for this camera")
    test_video_url = serializers.SerializerMethodField(help_text="The test video: a signed link for 15 minutes")
    credits_per_hour = serializers.SerializerMethodField(help_text="Estimated credits an hour while it keeps checking")

    class Meta:
        model = Camera
        fields = ["id", "location", "location_name", "name", "area", "feed_kind", "is_test", "audience",
                  "check_every_sec", "dress_code", "rules", "alert_confidence", "repeat_after_min",
                  "keep_evidence_days", "has_test_video", "test_video_url", "credits_per_hour", "is_active",
                  "last_checked_at"]
        read_only_fields = ["id", "last_checked_at"]

    def get_has_test_video(self, cam) -> bool:
        return bool(cam.test_video)

    def get_test_video_url(self, cam) -> str:
        from core.files import signed_url

        return signed_url(cam.test_video)

    def get_credits_per_hour(self, cam) -> str:
        cost = self.context.get("cost")
        if cost is None:
            cost = self.context["cost"] = services.cost_per_check()
        return services.per_hour(cost["milli_per_check"], cam.check_every_sec)["credits"]

    def validate_dress_code(self, value):
        return services.dress_code(value)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["dress_code"] = services.dress_code(instance.dress_code)  # every rule present, on or off
        return data

    def validate(self, attrs):
        inst = self.instance
        kind = attrs.get("feed_kind", inst.feed_kind if inst else Camera.FeedKind.LIVE)
        if inst is not None and inst.test_video and kind == Camera.FeedKind.LIVE:
            raise ValidationError({"feed_kind": "A camera with a test video is always a test feed. Remove the video "
                                                "first."})
        if inst is None:
            # A new test feed checks every 20 seconds unless told otherwise, so a demo shows alerts quickly; a new
            # kitchen or counter camera starts with that area's dress code.
            if kind == Camera.FeedKind.TEST and "check_every_sec" not in self.initial_data:
                attrs["check_every_sec"] = TEST_INTERVAL_SEC
            if "dress_code" not in attrs and attrs.get("area") in ("kitchen",):
                attrs["dress_code"] = dict(services.DRESS_PRESETS[attrs["area"]])
        return attrs


class CheckSerializer(serializers.ModelSerializer):
    camera_name = serializers.CharField(source="camera.name", read_only=True)
    frame_url = serializers.SerializerMethodField(help_text="The kept frame (only with a rule break): signed, 15 min")
    alerts = serializers.SerializerMethodField(help_text="Alerts this check raised (a rule already raised on this "
                                                         "camera in the last few minutes is not raised again)")

    class Meta:
        model = Check
        fields = ["id", "camera", "camera_name", "summary", "people", "queue", "tables", "issues", "violations",
                  "actions", "is_test", "loop_position_sec", "frame_url", "alerts", "created_at"]

    def get_alerts(self, check) -> list[str]:
        return [str(i) for i in check.alerts.values_list("id", flat=True)]

    def get_frame_url(self, check) -> str:
        from core.files import signed_url

        return signed_url(check.frame)


class AlertSerializer(serializers.ModelSerializer):
    camera_name = serializers.CharField(source="camera.name", read_only=True)
    rule_label = serializers.CharField(source="get_rule_display", read_only=True)
    screenshot_url = serializers.SerializerMethodField(
        help_text="The frame it was seen in: a signed link for 15 minutes (empty once the retention days pass)")

    class Meta:
        model = Alert
        fields = ["id", "camera", "camera_name", "rule", "rule_label", "person", "detail", "confidence", "severity",
                  "box", "loop_position_sec", "is_test", "status", "decided_at", "screenshot_url", "created_at"]

    def get_screenshot_url(self, alert) -> str:
        from core.files import signed_url

        return signed_url(alert.check_ref.frame) if alert.check_ref_id and alert.check_ref else ""


class FrameIn(serializers.Serializer):
    image = serializers.FileField()
    source = serializers.ChoiceField(["camera", "screen", "photo", "video"], required=False,
                                     help_text="Where the frame came from; a test video is always a test feed")
    loop_position = serializers.FloatField(required=False, min_value=0,
                                           help_text="Seconds into the test video when the frame was taken")


class VideoIn(serializers.Serializer):
    video = serializers.FileField(help_text="An MP4 or WebM up to 200 MB that you have the rights to")


class SetupOut(serializers.Serializer):
    presets = serializers.DictField(child=DressCodeSerializer(), help_text="Dress-code presets by area")
    credits_per_check = serializers.CharField()
    value_paise_per_check = serializers.IntegerField()
    basis = serializers.CharField(help_text="recent: this business's last checks; typical: before any check")
    min_seconds = serializers.IntegerField()
    max_seconds = serializers.IntegerField()
    test_default_seconds = serializers.IntegerField()


class CameraViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                    mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Cameras, and checking a frame from one. A frame is read by the AI and thrown away unless it shows a rule break."""

    perms = {"read": (VIEW, TEAM), "write": MANAGE, "check": (VIEW, TEAM), "checks": (VIEW, TEAM),
             "video": MANAGE, "remove_video": MANAGE, "setup": (VIEW, TEAM, MANAGE)}
    pin_allowed = True  # a phone or tablet left on the counter as a camera
    serializer_class = CameraSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Camera.all_objects.none()
        return scope_to_locations(self.request, services.visible(self.request.perms,
                                                                 Camera.objects.select_related("location")))

    def perform_create(self, serializer):
        if not location_in_scope(self.request, serializer.validated_data["location"].id):
            raise PermissionDenied("That location is not yours.")
        serializer.save()

    @extend_schema(request={"multipart/form-data": FrameIn}, responses=CheckSerializer)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def check(self, request, pk=None):
        from ai.llm import AIUnavailable

        camera = self.get_object()
        f = request.data.get("image")
        if f is None or f.size > 6_000_000 or f.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise ValidationError({"image": "Send a JPEG, PNG or WEBP frame under 6 MB."})
        extra = FrameIn(data={k: v for k, v in request.data.items() if k in ("source", "loop_position")}, partial=True)
        extra.is_valid(raise_exception=True)
        try:
            check = services.analyse(camera, f.read(), f.content_type, request.membership,
                                     source=extra.validated_data.get("source", ""),
                                     loop_position=extra.validated_data.get("loop_position"))
        except InsufficientCredits:
            return Response({"detail": "You're out of credits.", "code": "no_credits"}, status=402)
        except AIUnavailable:
            return Response({"detail": "The AI can't be reached right now.", "code": "ai_unavailable"}, status=503)
        return Response(CheckSerializer(check).data, status=201)

    @extend_schema(parameters=[OpenApiParameter("test", str, enum=TEST_CHOICES,
                                                description="Test-feed checks: include (default here) or exclude")],
                   responses=CheckSerializer(many=True))
    @action(detail=True, methods=["get"])
    def checks(self, request, pk=None):
        qs = self.get_object().checks.all()
        qs = services.test_filter(qs, request.query_params.get("test") or "include")
        return Response(CheckSerializer(qs[:30], many=True).data)

    @extend_schema(summary="Upload the camera's test video", request={"multipart/form-data": VideoIn},
                   responses=CameraSerializer)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def video(self, request, pk=None):
        """Upload a test video (MP4 or WebM, up to 200 MB) to play on loop as this camera; the camera becomes a test
        feed, so nothing it sees reaches Home, to-dos or reports."""
        camera = self.get_object()
        f = request.data.get("video")
        if f is None or f.size > MAX_VIDEO_BYTES or (getattr(f, "content_type", "") or "") not in VIDEO_TYPES:
            raise ValidationError({"video": "Attach an MP4 or WebM video up to 200 MB."})
        if camera.test_video:
            camera.test_video.delete(save=False)
        ext = "webm" if f.content_type == "video/webm" else "mp4"
        camera.test_video.save(f"{camera.id}.{ext}", f, save=False)
        camera.feed_kind = Camera.FeedKind.TEST
        camera.save(update_fields=["test_video", "feed_kind", "updated_at"])
        return Response(CameraSerializer(camera, context={"request": request}).data)

    @extend_schema(summary="Remove the camera's test video", request=None, responses=CameraSerializer)
    @video.mapping.delete
    def remove_video(self, request, pk=None):
        """Remove a camera's test video. The camera stays a test feed until you set it to live."""
        camera = self.get_object()
        if camera.test_video:
            camera.test_video.delete(save=False)
        camera.test_video = ""
        camera.save(update_fields=["test_video", "updated_at"])
        return Response(CameraSerializer(camera, context={"request": request}).data)

    @extend_schema(summary="Dress-code presets and what camera checks cost", responses=SetupOut)
    @action(detail=False, methods=["get"])
    def setup(self, request):
        """Dress-code presets by area (kitchen, counter, tables) and the credits one check uses, to estimate the
        cost an hour of a camera at its interval."""
        cost = services.cost_per_check()
        return Response({"presets": services.DRESS_PRESETS, "credits_per_check": cost["credits_per_check"],
                         "value_paise_per_check": cost["value_paise_per_check"], "basis": cost["basis"],
                         "min_seconds": MIN_INTERVAL_SEC, "max_seconds": MAX_INTERVAL_SEC,
                         "test_default_seconds": TEST_INTERVAL_SEC})


class AlertViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Camera alerts: dress-code and hygiene rule breaks (no gloves, not in uniform, hair not covered, no mask,
    jewellery at the prep counter) with the time, the camera, a screenshot and whether someone dealt with it."""

    perms = {"read": (VIEW, TEAM), "acknowledge": (VIEW, TEAM), "false_alarm": (VIEW, TEAM)}
    pin_allowed = True
    serializer_class = AlertSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Alert.all_objects.none()
        cameras = scope_to_locations(self.request, services.visible(self.request.perms, Camera.objects.all()))
        return Alert.objects.filter(camera__in=cameras).select_related("camera", "check_ref")

    @extend_schema(
        summary="Camera alerts (hygiene and dress code)",
        parameters=[
            OpenApiParameter("test", str, enum=TEST_CHOICES,
                             description="Test feeds: exclude (default: real cameras only), include or only"),
            OpenApiParameter("status", str, enum=[s for s, _ in Alert.Status.choices], description="Only this status"),
            OpenApiParameter("rule", str, enum=services.RULES, description="Only this rule"),
            OpenApiParameter("camera", OpenApiTypes.UUID, description="Only this camera"),
            OpenApiParameter("days", int, description="Look back this many days (default 1: today and last night)")],
        responses=AlertSerializer(many=True))
    def list(self, request, *args, **kwargs):
        """Camera alerts, newest first: which rule was broken (gloves, uniform, hair, mask, jewellery), on which
        camera, when, the person by place and clothing, how sure the AI was, a screenshot and the status. Real
        cameras only unless test=include or test=only."""
        from datetime import timedelta

        from django.utils import timezone

        p = request.query_params
        qs = services.test_filter(self.get_queryset(), p.get("test") or "exclude")
        try:
            days = max(1, min(30, int(p.get("days") or 1)))
        except ValueError:
            days = 1
        qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=days))
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("rule"):
            qs = qs.filter(rule=p["rule"])
        if p.get("camera"):
            qs = qs.filter(camera_id=p["camera"])
        return Response(AlertSerializer(qs[:100], many=True).data)

    def _decide(self, pk, status):
        alert = self.get_queryset().filter(pk=pk).first()
        if alert is None:
            from django.http import Http404

            raise Http404
        services.decide(alert, status, self.request.membership)
        return Response(AlertSerializer(alert).data)

    @extend_schema(summary="Acknowledge a camera alert", request=None, responses=AlertSerializer)
    @action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        """Mark a camera alert as seen and dealt with (its to-do, if any, is done)."""
        return self._decide(pk, Alert.Status.ACKNOWLEDGED)

    @extend_schema(summary="Mark a camera alert as a false alarm", request=None, responses=AlertSerializer)
    @action(detail=True, methods=["post"], url_path="false-alarm")
    def false_alarm(self, request, pk=None):
        """Mark a camera alert as a false alarm: the AI got it wrong (its to-do, if any, is skipped)."""
        return self._decide(pk, Alert.Status.FALSE_ALARM)


class OverviewView(AppViewMixin, APIView):
    """Cameras at a glance: each camera's latest check (people, queue, issues), checks today, open issues and today's
    hygiene and dress-code alerts. Real cameras only unless test=include."""

    perms = {"read": (VIEW, TEAM)}
    pin_allowed = True

    @extend_schema(parameters=[OpenApiParameter("location", str),
                               OpenApiParameter("test", str, enum=TEST_CHOICES,
                                                description="Test feeds: exclude (default), include or only")],
                   responses=OpenApiTypes.OBJECT)
    def get(self, request):
        allowed = getattr(request, "allowed_location_ids", None)
        ids = [request.query_params["location"]] if request.query_params.get("location") else (
            [str(x) for x in allowed] if allowed is not None else None)
        test = request.query_params.get("test") or "exclude"
        return Response(services.overview(ids, request.perms, test if test in TEST_CHOICES else "exclude"))

