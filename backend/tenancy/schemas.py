"""Response shapes for the OpenAPI schema. The web app's TypeScript types are generated from these."""

from rest_framework import serializers


class LocationBrief(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    city = serializers.CharField()


class BusinessBrief(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    template = serializers.CharField()
    business_kind = serializers.CharField(help_text="The owner's own name for what they run (Not listed); else empty")
    role = serializers.CharField()
    default_language = serializers.CharField()
    locations = LocationBrief(many=True, help_text="Outlets this person works at in that business")


class UserOut(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    phone = serializers.CharField(allow_null=True)  # null for counter-PIN-only staff
    email = serializers.EmailField(allow_null=True)
    language = serializers.CharField()
    is_platform_staff = serializers.BooleanField()
    terms_accepted = serializers.BooleanField()  # accepted the current Terms and Privacy version


class MeResponse(serializers.Serializer):
    user = UserOut()
    businesses = BusinessBrief(many=True)


class TemplateOut(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    description = serializers.CharField()
    available = serializers.BooleanField()
    vocabulary = serializers.DictField(child=serializers.CharField())
    modules = serializers.ListField(child=serializers.CharField(), help_text="Switchable modules it turns on")


class ModuleChoice(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    description = serializers.CharField()
    core = serializers.BooleanField(help_text="Always on")
    available = serializers.BooleanField(help_text="Built and ready; only these can be picked")


class StateOut(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()


class NavItemOut(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    href = serializers.CharField()
    available = serializers.BooleanField()
    module = serializers.CharField()


class NavGroupOut(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    items = NavItemOut(many=True)


class ModuleOut(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    spec = serializers.CharField()
    core = serializers.BooleanField()
    enabled = serializers.BooleanField()
    available = serializers.BooleanField()
    description = serializers.CharField(required=False)


class SessionTenant(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    template = serializers.CharField()
    business_kind = serializers.CharField(help_text="The owner's own name for what they run (Not listed); else empty")
    currency = serializers.CharField()
    timezone = serializers.CharField()
    default_language = serializers.CharField()
    vocabulary = serializers.DictField(child=serializers.CharField())
    trial_days_left = serializers.IntegerField(allow_null=True)


class SessionRole(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()


class SessionMembership(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    all_locations = serializers.BooleanField()
    role = SessionRole()
    location_ids = serializers.ListField(child=serializers.UUIDField())
    has_pin = serializers.BooleanField()


class SessionLocation(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    code = serializers.CharField()
    city = serializers.CharField()


class SessionResponse(serializers.Serializer):
    scope = serializers.ChoiceField(choices=["user", "pin"])
    tenant = SessionTenant()
    membership = SessionMembership()
    permissions = serializers.ListField(child=serializers.CharField())
    modules = ModuleOut(many=True)
    nav = NavGroupOut(many=True)
    locations = SessionLocation(many=True)


class ModuleSwitched(serializers.Serializer):
    key = serializers.CharField()
    enabled = serializers.BooleanField()


class CreditUse(serializers.Serializer):
    feature = serializers.CharField()
    label = serializers.CharField()
    credits = serializers.DecimalField(max_digits=14, decimal_places=3)


class CreditRate(serializers.Serializer):
    feature = serializers.CharField()
    label = serializers.CharField()
    per_unit = serializers.DictField(child=serializers.CharField())


class CreditsSummary(serializers.Serializer):
    balance = serializers.DecimalField(max_digits=14, decimal_places=3)
    monthly_allowance = serializers.DecimalField(max_digits=14, decimal_places=3)
    used_this_month = serializers.DecimalField(max_digits=14, decimal_places=3)
    low_balance = serializers.BooleanField()
    by_feature = CreditUse(many=True)
    rates = CreditRate(many=True)
