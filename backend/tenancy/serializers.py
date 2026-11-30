from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from accounts.models import User
from core.i18n import LANGUAGE_CHOICES
from core.india import GST_STATES
from core.validators import mask_phone, normalize_phone, validate_gstin

from .models import Device, Location, Membership


def _django_to_drf(exc: DjangoValidationError):
    return serializers.ValidationError(exc.messages)


class PhoneField(serializers.CharField):
    def to_internal_value(self, data):
        try:
            return normalize_phone(super().to_internal_value(data))
        except DjangoValidationError as exc:
            raise _django_to_drf(exc) from exc


class UserSerializer(serializers.ModelSerializer):
    accept_terms = serializers.BooleanField(write_only=True, required=False)
    terms_accepted = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "name", "phone", "email", "language", "is_platform_staff", "accept_terms", "terms_accepted"]
        read_only_fields = ["id", "phone", "is_platform_staff"]

    def get_terms_accepted(self, user) -> bool:
        from django.conf import settings

        return bool(user.terms_accepted_at) and user.terms_version == settings.LEGAL["VERSION"]

    def update(self, instance, validated_data):
        from django.conf import settings
        from django.utils import timezone

        if validated_data.pop("accept_terms", False):
            instance.terms_accepted_at = timezone.now()
            instance.terms_version = settings.LEGAL["VERSION"]
        return super().update(instance, validated_data)


class LocationSerializer(serializers.ModelSerializer):
    state_name = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ["id", "name", "code", "address_line1", "address_line2", "city", "state_code", "state_name",
                  "pincode", "gst_scheme", "gstin", "fssai_number", "phone", "timezone", "is_active",
                  "latitude", "longitude", "clock_radius_m"]
        read_only_fields = ["id"]
        extra_kwargs = {"code": {"required": False, "allow_blank": True}}

    def get_state_name(self, obj) -> str:
        return GST_STATES.get(obj.state_code, "")

    def validate_state_code(self, value):
        if value not in GST_STATES:
            raise serializers.ValidationError("Choose a valid state.")
        return value

    def validate_pincode(self, value):
        if value and not (value.isdigit() and len(value) == 6):
            raise serializers.ValidationError("PIN code must be 6 digits.")
        return value

    def validate_code(self, value):
        return (value or "").strip().upper()

    def validate_fssai_number(self, value):
        value = (value or "").strip()
        if value and not (value.isdigit() and len(value) == 14):
            raise serializers.ValidationError("FSSAI licence number must be 14 digits.")
        return value

    def validate(self, attrs):
        state = attrs.get("state_code", getattr(self.instance, "state_code", None))
        gstin = attrs.get("gstin", getattr(self.instance, "gstin", ""))
        scheme = attrs.get("gst_scheme", getattr(self.instance, "gst_scheme", "regular"))
        if scheme == "unregistered" and gstin:
            raise serializers.ValidationError({"gstin": "A business not registered for GST has no GSTIN."})
        if gstin:
            try:
                attrs["gstin"] = validate_gstin(gstin, state)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"gstin": exc.messages}) from exc
        return attrs


class BusinessWordsSerializer(serializers.Serializer):
    """What the owner calls things, as plurals (the singulars are worked out). Empty means the usual word."""

    customers = serializers.CharField(max_length=40, required=False, allow_blank=True, help_text="e.g. Patients")
    items = serializers.CharField(max_length=40, required=False, allow_blank=True, help_text="e.g. Medicines")
    catalog = serializers.CharField(max_length=40, required=False, allow_blank=True, help_text="e.g. Price list")
    resources = serializers.CharField(max_length=40, required=False, allow_blank=True, help_text="e.g. Screens")


class BusinessCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    template = serializers.CharField(max_length=30)
    language = serializers.ChoiceField(choices=LANGUAGE_CHOICES, default="en")
    location = LocationSerializer()
    google_place_id = serializers.CharField(max_length=300, required=False, allow_blank=True, default="",
                                            help_text="The business on Google, to show its rating and reviews")
    business_kind = serializers.CharField(
        max_length=60, required=False, allow_blank=True,
        help_text="What the owner runs, in their words (e.g. Cinema). Needed for the `custom` (Not listed) template")
    modules = serializers.ListField(
        child=serializers.CharField(max_length=40), required=False, max_length=40,
        help_text="Switchable modules to turn on (core modules are always on). Left out: the template's own set")
    vocabulary = BusinessWordsSerializer(required=False, help_text="The owner's own words for customers and items")

    def validate_modules(self, value):
        from .modules import PICKABLE_MODULE_KEYS

        wrong = sorted({key for key in value if key not in PICKABLE_MODULE_KEYS})
        if wrong:
            raise serializers.ValidationError(f"These can't be switched on: {', '.join(wrong)}.")
        return sorted(set(value))

    def validate(self, attrs):
        from .templates import CUSTOM

        attrs["business_kind"] = (attrs.get("business_kind") or "").strip()
        if attrs["template"] == CUSTOM and not attrs["business_kind"]:
            raise serializers.ValidationError({"business_kind": "Say what kind of business you run."})
        return attrs


class MemberSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    location_ids = serializers.SerializerMethodField()
    has_pin = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["id", "user", "role", "status", "title", "all_locations", "location_ids", "has_pin", "joined_at"]

    def get_user(self, m) -> dict:
        can_see_phone = "people.members.manage" in self.context["request"].perms
        phone = m.user.phone or ""
        return {"id": str(m.user.id), "name": m.user.name, "pin_only": not m.user.phone,
                "phone": phone if can_see_phone else mask_phone(phone)}

    def get_role(self, m) -> dict:
        return {"id": str(m.role.id), "key": m.role.key, "name": m.role.name, "rank": m.role.rank}

    def get_location_ids(self, m) -> list[str]:
        return [str(i) for i in m.location_ids()] if not m.all_locations else []

    def get_has_pin(self, m) -> bool:
        return bool(m.pin_hash)


class MemberInviteSerializer(serializers.Serializer):
    phone = PhoneField(required=False, allow_blank=True, allow_null=True,
                       help_text="Leave empty for counter staff who only use a PIN")
    name = serializers.CharField(max_length=120)
    role_id = serializers.UUIDField()
    title = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    all_locations = serializers.BooleanField(default=False)
    location_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    pin = serializers.RegexField(r"^\d{4,6}$", required=False, allow_blank=True, default="",
                                 error_messages={"invalid": "PIN must be 4 to 6 digits."})

    def validate(self, attrs):
        if not attrs["all_locations"] and not attrs["location_ids"]:
            raise serializers.ValidationError({"location_ids": "Choose at least one location, or all locations."})
        if not attrs.get("phone") and not attrs.get("pin"):
            raise serializers.ValidationError({"pin": "Without a phone number, set a counter PIN (4 to 6 digits)."})
        return attrs


class MemberUpdateSerializer(serializers.Serializer):
    role_id = serializers.UUIDField(required=False)
    title = serializers.CharField(max_length=80, required=False, allow_blank=True)
    all_locations = serializers.BooleanField(required=False)
    location_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    status = serializers.ChoiceField(choices=[Membership.Status.ACTIVE, Membership.Status.SUSPENDED], required=False)


class PinSerializer(serializers.Serializer):
    pin = serializers.RegexField(r"^\d{4,6}$", error_messages={"invalid": "PIN must be 4 to 6 digits."})


class ModuleUpdateSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


class DeviceSerializer(serializers.ModelSerializer):
    location_name = serializers.CharField(source="location.name", read_only=True)

    class Meta:
        model = Device
        fields = ["id", "name", "kind", "location", "location_name", "is_active", "last_seen_at", "created_at"]
        read_only_fields = ["id", "is_active", "last_seen_at", "created_at"]
