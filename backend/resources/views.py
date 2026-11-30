from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from access.api import AppViewMixin, location_in_scope, query_location, scope_to_locations
from audit.services import record

from . import services
from .models import Floor, Resource
from .services import transition


class ResourceSerializer(serializers.ModelSerializer):
    seconds_in_status = serializers.SerializerMethodField()
    cleaning_overdue = serializers.SerializerMethodField()

    class Meta:
        model = Resource
        fields = ["id", "location", "name", "kind", "capacity", "cleanup_minutes", "status", "status_since",
                  "seconds_in_status", "cleaning_overdue", "position", "is_active", "floor", "guests", "seated_at",
                  "waiter", "joined_to"]
        read_only_fields = ["id", "status", "status_since", "guests", "seated_at", "waiter", "joined_to"]

    def validate(self, attrs):
        floor = attrs.get("floor")
        location = attrs.get("location") or getattr(self.instance, "location", None)
        if floor and location and floor.location_id != location.id:
            raise serializers.ValidationError({"floor": "That floor is at another place."})
        return attrs

    def get_seconds_in_status(self, r) -> int:
        return int((timezone.now() - r.status_since).total_seconds())

    def get_cleaning_overdue(self, r) -> bool:
        waiting = r.status in (Resource.Status.NEEDS_CLEANING, Resource.Status.CLEANING)
        return waiting and self.get_seconds_in_status(r) > r.cleanup_minutes * 60


class FloorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Floor
        fields = ["id", "location", "name", "position", "is_active"]
        read_only_fields = ["id"]


class SeatIn(serializers.Serializer):
    guests = serializers.IntegerField(min_value=1, max_value=services.MAX_GUESTS)
    waiter = serializers.UUIDField(required=False, allow_null=True, help_text="Who serves them (default: you)")
    override = serializers.BooleanField(default=False)


class GuestsIn(serializers.Serializer):
    guests = serializers.IntegerField(min_value=1, max_value=services.MAX_GUESTS)


class OtherTableIn(serializers.Serializer):
    to = serializers.UUIDField()


class SeatOut(serializers.Serializer):
    n = serializers.IntegerField()
    taken = serializers.BooleanField()
    extra = serializers.BooleanField(required=False)


class BoardBillOut(serializers.Serializer):
    order = serializers.UUIDField()
    total_paise = serializers.IntegerField()
    bills = serializers.IntegerField()


class BoardTableOut(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    kind = serializers.ChoiceField(choices=Resource.Kind.choices)
    capacity = serializers.IntegerField()
    status = serializers.ChoiceField(choices=Resource.Status.choices)
    seconds_in_status = serializers.IntegerField()
    cleaning_overdue = serializers.BooleanField()
    guests = serializers.IntegerField()
    seated_minutes = serializers.IntegerField(allow_null=True)
    waiter_name = serializers.CharField()
    joined_to = serializers.UUIDField(allow_null=True)
    joined_to_name = serializers.CharField()
    joined = serializers.ListField(child=serializers.CharField())
    bill = BoardBillOut(allow_null=True)
    seats = SeatOut(many=True)


class BoardFloorOut(serializers.Serializer):
    id = serializers.UUIDField(allow_null=True)
    name = serializers.CharField()
    location = serializers.UUIDField(allow_null=True)
    tables = BoardTableOut(many=True)
    seats = serializers.IntegerField()
    guests = serializers.IntegerField()
    free = serializers.IntegerField()
    in_use = serializers.IntegerField()
    open_bills_paise = serializers.IntegerField()


class BoardOut(serializers.Serializer):
    floors = BoardFloorOut(many=True)
    guests = serializers.IntegerField()
    seats = serializers.IntegerField()
    free = serializers.IntegerField()
    in_use = serializers.IntegerField()


class TransitionSerializer(serializers.Serializer):
    to = serializers.ChoiceField(choices=Resource.Status.choices)
    override = serializers.BooleanField(default=False)


class ResourceViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                      viewsets.GenericViewSet):
    """The floor board: every table, chair, station and room, and its cleaning status (spec M26)."""

    perms = {"list": "resources.status.view", "create": "resources.setup.manage",
             "partial_update": "resources.setup.manage", "update": "resources.setup.manage",
             "transition": "resources.turnover.mark", "board": "resources.status.view",
             "seat": "resources.turnover.mark", "guests": "resources.turnover.mark",
             "move": "resources.turnover.mark", "join": "resources.turnover.mark",
             "unjoin": "resources.turnover.mark"}
    pin_allowed = True
    serializer_class = ResourceSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Resource.all_objects.none()
        qs = scope_to_locations(self.request, Resource.objects.all())
        if location := query_location(self.request):
            qs = qs.filter(location_id=location)
        if self.action == "list":
            qs = qs.filter(is_active=True)
        return qs

    @extend_schema(parameters=[OpenApiParameter("location", str)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer):
        if not location_in_scope(self.request, serializer.validated_data["location"].id):
            raise PermissionDenied("That location is not yours.")
        resource = serializer.save()
        record("resource.created", entity=resource, summary=f"{resource.name} added")

    @extend_schema(request=TransitionSerializer, responses=ResourceSerializer)
    @action(detail=True, methods=["post"])
    def transition(self, request, pk=None):
        resource = self.get_object()
        ser = TransitionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        transition(resource, ser.validated_data["to"], request.membership, request.perms,
                   override=ser.validated_data["override"])
        return Response(ResourceSerializer(resource).data)

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=BoardOut)
    @action(detail=False, methods=["get"])
    def board(self, request):
        """Floors, then the tables on each, then the seats at each table: who is sitting where, with open bills."""
        qs = scope_to_locations(request, Resource.objects.filter(is_active=True))
        floors = scope_to_locations(request, Floor.objects.filter(is_active=True))
        if location := query_location(request):
            qs, floors = qs.filter(location_id=location), floors.filter(location_id=location)
        return Response(services.board(qs, list(floors)))

    def _other(self, request, key="to"):
        ser = OtherTableIn(data=request.data)
        ser.is_valid(raise_exception=True)
        other = scope_to_locations(request, Resource.objects.filter(is_active=True)).filter(
            id=ser.validated_data["to"]).first()
        if other is None:
            raise ValidationError({"to": "Table not found."})
        return other

    @extend_schema(request=SeatIn, responses=ResourceSerializer)
    @action(detail=True, methods=["post"])
    def seat(self, request, pk=None):
        """Seat a party: how many people, and who serves them."""
        from tenancy.models import Membership

        resource = self.get_object()
        ser = SeatIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        waiter = Membership.objects.filter(id=d["waiter"], status=Membership.Status.ACTIVE).first() if d.get("waiter") else None
        services.seat(resource, d["guests"], request.membership, request.perms, waiter=waiter, override=d["override"])
        return Response(ResourceSerializer(resource).data)

    @extend_schema(request=GuestsIn, responses=ResourceSerializer)
    @action(detail=True, methods=["post"])
    def guests(self, request, pk=None):
        resource = self.get_object()
        ser = GuestsIn(data=request.data)
        ser.is_valid(raise_exception=True)
        services.set_guests(resource, ser.validated_data["guests"])
        return Response(ResourceSerializer(resource).data)

    @extend_schema(request=OtherTableIn, responses=ResourceSerializer)
    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        """Move the party and their open bill to another free table."""
        to = services.move(self.get_object(), self._other(request), request.membership, request.perms)
        return Response(ResourceSerializer(to).data)

    @extend_schema(request=OtherTableIn, responses=ResourceSerializer)
    @action(detail=True, methods=["post"])
    def join(self, request, pk=None):
        """Push a free table together with this one for a bigger group."""
        main = services.join(self.get_object(), self._other(request), request.membership, request.perms)
        return Response(ResourceSerializer(main).data)

    @extend_schema(request=None, responses=ResourceSerializer)
    @action(detail=True, methods=["post"])
    def unjoin(self, request, pk=None):
        main = services.unjoin(self.get_object(), request.membership, request.perms)
        return Response(ResourceSerializer(main).data)


class FloorViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                   viewsets.GenericViewSet):
    """Floors and sections (Ground floor, Terrace). Removing one keeps its tables, without a floor."""

    perms = {"list": "resources.status.view", "create": "resources.setup.manage",
             "partial_update": "resources.setup.manage", "update": "resources.setup.manage",
             "destroy": "resources.setup.manage"}
    serializer_class = FloorSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Floor.all_objects.none()
        qs = scope_to_locations(self.request, Floor.objects.filter(is_active=True))
        if location := query_location(self.request):
            qs = qs.filter(location_id=location)
        return qs

    @extend_schema(parameters=[OpenApiParameter("location", str)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer):
        if not location_in_scope(self.request, serializer.validated_data["location"].id):
            raise PermissionDenied("That location is not yours.")
        floor = serializer.save()
        record("floor.created", entity=floor, summary=f"Floor {floor.name} added")

    def destroy(self, request, *args, **kwargs):
        floor = self.get_object()
        Resource.objects.filter(floor=floor).update(floor=None)
        floor.is_active = False
        floor.save(update_fields=["is_active", "updated_at"])
        record("floor.removed", entity=floor, summary=f"Floor {floor.name} removed")
        return Response(status=204)
