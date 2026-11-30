import logging

from django.conf import settings
from django.contrib.auth.hashers import make_password
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, scope_to_locations
from access.models import Role
from access.services import assert_can_assign
from accounts.models import User
from audit.services import record
from core.india import GST_STATES
from messaging import service as messaging
from messaging.providers import DeliveryError
from metering import credits

from . import schemas
from .models import Device, Location, Membership, MembershipLocation, TenantModule
from .modules import MODULES
from .serializers import (
    BusinessCreateSerializer,
    DeviceSerializer,
    LocationSerializer,
    MemberInviteSerializer,
    MemberSerializer,
    MemberUpdateSerializer,
    ModuleUpdateSerializer,
    PinSerializer,
    UserSerializer,
)
from .services import (
    activate_invites,
    build_session,
    create_business,
    create_location,
    enabled_modules,
    hash_device_token,
    new_device_token,
)
from .templates import DEFAULT_VOCABULARY, TEMPLATES

log = logging.getLogger("tenancy")

LOCATION_FIELDS = ["name", "code", "address_line1", "address_line2", "city", "state_code", "pincode", "gst_scheme",
                   "gstin", "fssai_number", "phone", "is_active"]


# --- Signed in, no business selected -----------------------------------------------------------

def _my_locations(membership, user_id) -> list[dict]:
    """The outlets this person works at in that business (all of them for owners and all-location roles)."""
    from core.context import tenant_context

    with tenant_context(membership.tenant_id, user_id, membership.id):
        qs = Location.objects.filter(is_active=True).order_by("created_at")
        if not membership.all_locations:
            qs = qs.filter(member_links__membership_id=membership.id)
        return [{"id": str(loc.id), "name": loc.name, "city": loc.city} for loc in qs]


class MeView(AppViewMixin, APIView):
    """Who am I, and which businesses do I belong to (for the business switcher)."""

    tenant_required = False
    pin_allowed = True

    def _payload(self, request):
        activate_invites(request.user)
        memberships = (
            Membership.all_objects.select_related("tenant", "role")
            .filter(user=request.user, status=Membership.Status.ACTIVE, tenant__status="active")
            .order_by("tenant__name")
        )
        return {
            "user": UserSerializer(request.user).data,
            "businesses": [
                {"id": str(m.tenant_id), "name": m.tenant.name, "template": m.tenant.template,
                 "business_kind": m.tenant.business_kind, "role": m.role.name, "default_language": m.tenant.default_language,
                 "locations": _my_locations(m, request.user.id)}
                for m in memberships
            ],
        }

    @extend_schema(responses=schemas.MeResponse)
    def get(self, request):
        return Response(self._payload(request))

    @extend_schema(request=UserSerializer, responses=schemas.MeResponse)
    def patch(self, request):
        ser = UserSerializer(request.user, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(self._payload(request))


class TemplatesView(AppViewMixin, APIView):
    tenant_required = False

    @extend_schema(responses=schemas.TemplateOut(many=True))
    def get(self, request):
        return Response([
            {"key": t.key, "label": t.label, "description": t.description, "available": t.available,
             "vocabulary": t.vocabulary, "modules": list(t.modules)}
            for t in TEMPLATES.values()
        ])


class ModuleChoicesView(AppViewMixin, APIView):
    """Every module, for sign-up's "Not listed" step: core ones are always on; the rest can be picked if built."""

    tenant_required = False

    @extend_schema(responses=schemas.ModuleChoice(many=True))
    def get(self, request):
        return Response([
            {"key": m.key, "label": m.label.format(**DEFAULT_VOCABULARY), "description": m.description,
             "core": m.core, "available": m.available}
            for m in MODULES.values()
        ])


class StatesView(AppViewMixin, APIView):
    tenant_required = False

    @extend_schema(responses=schemas.StateOut(many=True))
    def get(self, request):
        return Response([{"code": c, "name": n} for c, n in sorted(GST_STATES.items(), key=lambda kv: kv[1])])


class BusinessCreateView(AppViewMixin, APIView):
    tenant_required = False

    @extend_schema(request=BusinessCreateSerializer, responses=inline_serializer("BusinessCreated", {
        "id": serializers.UUIDField(), "name": serializers.CharField()}))
    def post(self, request):
        if not UserSerializer(request.user).data["terms_accepted"]:
            raise ValidationError({"terms": "Please accept the terms of service and privacy policy first."})
        ser = BusinessCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        tenant = create_business(owner=request.user, name=data["name"], template_key=data["template"],
                                 location=dict(data["location"]), language=data["language"],
                                 modules=data.get("modules"), business_kind=data["business_kind"],
                                 words=data.get("vocabulary"))
        if data.get("google_place_id"):
            from core.context import tenant_context
            from integrations import google
            from integrations import services as google_services
            from tenancy.models import Location

            with tenant_context(tenant.id):
                try:
                    google_services.link(Location.objects.order_by("created_at").first(), data["google_place_id"])
                except google.PlacesUnavailable:
                    pass  # the business is made; the owner can link Google later in Locations
        return Response({"id": str(tenant.id), "name": tenant.name}, status=status.HTTP_201_CREATED)


# --- Inside a business (X-Tenant-Id) -------------------------------------------------------------

class SessionView(AppViewMixin, APIView):
    """Everything the app shell needs: business, my role, permissions, modules, menus, my locations."""

    perms = None  # any active member
    pin_allowed = True

    @extend_schema(responses=schemas.SessionResponse)
    def get(self, request):
        return Response(build_session(request))


class LocationViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.RetrieveModelMixin,
                      mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Outlets (branches): name, address, GSTIN and GST scheme, FSSAI number, phone and clock-in radius."""

    perms = {"read": "business.locations.view", "write": "business.locations.manage"}
    serializer_class = LocationSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no tenant, so no query
            return Location.all_objects.none()
        return scope_to_locations(self.request, Location.objects.all(), field="id")

    def perform_create(self, serializer):
        if self.request.allowed_location_ids is not None:
            raise PermissionDenied("Only people who manage all locations can add a location.")
        location = create_location(**serializer.validated_data)
        serializer.instance = location
        record("location.created", entity=location, summary=f"Location {location.name} added",
               after={f: getattr(location, f) for f in LOCATION_FIELDS})

    def perform_update(self, serializer):
        before = {f: getattr(serializer.instance, f) for f in LOCATION_FIELDS}
        location = serializer.save()
        after = {f: getattr(location, f) for f in LOCATION_FIELDS}
        changed = {k: v for k, v in after.items() if before[k] != v}
        if changed:
            record("location.updated", entity=location, summary=f"Location {location.name} updated",
                   before={k: before[k] for k in changed}, after=changed)


class MemberViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    perms = {"list": "people.members.view", "retrieve": "people.members.view", "create": "people.members.manage",
             "partial_update": "people.members.manage", "pin": None}
    serializer_class = MemberSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Membership.all_objects.none()
        qs = Membership.objects.select_related("user", "role").exclude(role__key="ai_manager")
        allowed = self.request.allowed_location_ids
        if allowed is not None:
            # Managers of some locations see people who work at any of those locations.
            ids = MembershipLocation.objects.filter(location_id__in=allowed).values("membership_id")
            qs = qs.filter(id__in=ids)
        return qs

    @staticmethod
    def _check_owner_limit(role) -> None:
        limit = settings.APP_AUTH["MAX_OWNERS"]
        if role.key == "owner" and Membership.objects.filter(
                role__key="owner", status__in=[Membership.Status.ACTIVE, Membership.Status.INVITED]).count() >= limit:
            raise ValidationError({"role_id": f"A business can have at most {limit} owners."})

    def _set_locations(self, membership, all_locations: bool, location_ids) -> None:
        MembershipLocation.objects.filter(membership=membership).delete()
        if not all_locations:
            valid = set(Location.objects.filter(id__in=location_ids).values_list("id", flat=True))
            if valid != set(location_ids):
                raise ValidationError({"location_ids": "Unknown location."})
            MembershipLocation.objects.bulk_create(
                [MembershipLocation(tenant_id=membership.tenant_id, membership=membership, location_id=lid)
                 for lid in location_ids]
            )

    @extend_schema(request=MemberInviteSerializer, responses=MemberSerializer)
    def create(self, request):
        ser = MemberInviteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        role = Role.objects.filter(id=d["role_id"]).first()
        if role is None:
            raise ValidationError({"role_id": "Unknown role."})
        assert_can_assign(request.membership, role, all_locations=d["all_locations"], location_ids=d["location_ids"])
        self._check_owner_limit(role)
        phone = d.get("phone") or None
        if phone:
            # People with a phone are invited and become active the first time they open the app.
            user = User.objects.filter(phone=phone).first() or User.objects.create_user(phone, name=d["name"])
            if Membership.objects.filter(user=user).exists():
                raise ValidationError({"phone": "This person is already in your team."})
            member_status = Membership.Status.INVITED
        else:
            # Counter-only staff (helpers, waiters): no phone, no app sign-in, just a PIN on shared devices.
            user = User.objects.create_user(None, name=d["name"])
            member_status = Membership.Status.ACTIVE
        membership = Membership.objects.create(
            user=user, role=role, title=d["title"], all_locations=d["all_locations"], invited_by=request.user,
            status=member_status, pin_hash=make_password(d["pin"]) if d.get("pin") else "")
        self._set_locations(membership, d["all_locations"], d["location_ids"])
        record("member.added", entity=membership, summary=f"{user.name or user.phone} added as {role.name}",
               after={"role": role.key, "all_locations": d["all_locations"], "pin_only": phone is None,
                      "location_ids": [str(i) for i in d["location_ids"]]})
        if phone:
            try:
                messaging.send_invite(phone, request.tenant.name, request.user.name or request.tenant.name)
            except DeliveryError as exc:  # the person is added either way; they can still sign in
                log.warning("Invite message to %s failed: %s", phone, exc)
        return Response(MemberSerializer(membership, context={"request": request}).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=MemberUpdateSerializer, responses=MemberSerializer)
    def partial_update(self, request, pk=None):
        membership = self.get_object()
        ser = MemberUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        actor = request.membership
        if membership.role.rank < actor.role.rank:
            raise PermissionDenied("You cannot change someone ranked above you.")
        before = {"role": membership.role.key, "status": membership.status, "title": membership.title,
                  "all_locations": membership.all_locations}

        new_role = membership.role
        if "role_id" in d:
            new_role = Role.objects.filter(id=d["role_id"]).first()
            if new_role is None:
                raise ValidationError({"role_id": "Unknown role."})
        all_locations = d.get("all_locations", membership.all_locations)
        location_ids = d.get("location_ids", membership.location_ids())
        if "role_id" in d or "all_locations" in d or "location_ids" in d:
            assert_can_assign(actor, new_role, all_locations=all_locations, location_ids=location_ids)
        if new_role.key == "owner" and membership.role.key != "owner":
            self._check_owner_limit(new_role)

        leaving_owner = membership.role.key == "owner" and (
            new_role.key != "owner" or d.get("status") == Membership.Status.SUSPENDED)
        if leaving_owner and not Membership.objects.filter(role__key="owner", status="active").exclude(
                id=membership.id).exists():
            raise ValidationError({"detail": "A business must always have at least one active owner."})

        membership.role = new_role
        membership.all_locations = all_locations
        if "title" in d:
            membership.title = d["title"]
        if "status" in d:
            membership.status = d["status"]
        membership.save()
        if "all_locations" in d or "location_ids" in d:
            self._set_locations(membership, all_locations, location_ids)
        after = {"role": membership.role.key, "status": membership.status, "title": membership.title,
                 "all_locations": membership.all_locations}
        record("member.updated", entity=membership, summary=f"{membership.user.name or membership.user.phone} updated",
               before=before, after=after)
        return Response(MemberSerializer(membership, context={"request": request}).data)

    @extend_schema(request=PinSerializer, responses=None)
    @action(detail=True, methods=["post"])
    def pin(self, request, pk=None):
        """Set a PIN for counter sign-in. Anyone can set their own; managers can set their team's."""
        membership = Membership.objects.filter(id=pk).first()
        if membership is None:
            raise NotFound()
        is_self = membership.id == request.membership.id
        if not is_self and "people.members.manage" not in request.perms:
            raise PermissionDenied()
        ser = PinSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        membership.pin_hash = make_password(ser.validated_data["pin"])
        membership.save(update_fields=["pin_hash", "updated_at"])
        record("member.pin_set", entity=membership, summary="Counter PIN set" + (" (own)" if is_self else ""))
        return Response(status=status.HTTP_204_NO_CONTENT)


class ModuleViewSet(AppViewMixin, viewsets.ViewSet):
    perms = {"list": "business.settings.view", "partial_update": "business.modules.manage"}
    lookup_field = "key"

    @extend_schema(responses=schemas.ModuleOut(many=True))
    def list(self, request):
        enabled = enabled_modules()
        return Response([
            {"key": m.key, "label": m.label, "spec": m.spec, "core": m.core, "enabled": m.key in enabled,
             "available": m.available, "description": m.description}
            for m in MODULES.values()
        ])

    @extend_schema(request=ModuleUpdateSerializer, responses=schemas.ModuleSwitched,
                   parameters=[OpenApiParameter("key", str, OpenApiParameter.PATH)])
    def partial_update(self, request, key=None):
        module = MODULES.get(key)
        if module is None:
            raise NotFound()
        if module.core:
            raise ValidationError({"detail": "Core modules are always on."})
        ser = ModuleUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        row, _ = TenantModule.objects.get_or_create(key=key)
        if row.enabled != ser.validated_data["enabled"]:
            row.enabled = ser.validated_data["enabled"]
            row.save(update_fields=["enabled", "updated_at"])
            record("module.switched", entity=row, summary=f"{module.label} switched {'on' if row.enabled else 'off'}",
                   after={"key": key, "enabled": row.enabled})
        return Response({"key": key, "enabled": row.enabled})


class DeviceViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    perms = {"read": "business.devices.manage", "write": "business.devices.manage"}
    serializer_class = DeviceSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Device.all_objects.none()
        return scope_to_locations(self.request, Device.objects.select_related("location"))

    @extend_schema(request=DeviceSerializer, responses=inline_serializer("DeviceRegistered", {
        "device": DeviceSerializer(), "token": serializers.CharField()}))
    def create(self, request):
        ser = DeviceSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        location = ser.validated_data["location"]
        if not location_in_scope(request, location.id):
            raise PermissionDenied("You can only register devices at your own locations.")
        token = new_device_token(request.tenant.id)
        device = Device.objects.create(name=ser.validated_data["name"], kind=ser.validated_data["kind"],
                                       location=location, token_hash=hash_device_token(token),
                                       registered_by=request.membership)
        record("device.registered", entity=device, summary=f"Device {device.name} registered at {location.name}")
        # The token is shown ONCE; only its hash is stored.
        return Response({"device": DeviceSerializer(device).data, "token": token}, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=DeviceSerializer)
    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        device = self.get_queryset().filter(id=pk).first()
        if device is None:
            raise NotFound()
        device.is_active = False
        device.save(update_fields=["is_active", "updated_at"])
        record("device.deactivated", entity=device, summary=f"Device {device.name} deactivated")
        return Response(DeviceSerializer(device).data)


class CreditsView(AppViewMixin, APIView):
    """Credits and usage as clients see them: credits only, never our costs (spec §18)."""

    perms = {"read": "business.credits.view"}

    @extend_schema(responses=schemas.CreditsSummary)
    def get(self, request):
        return Response(credits.summary())
