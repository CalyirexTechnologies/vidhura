"""Tenant (a business) -> Locations -> Members with roles (spec §4.1)."""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.i18n import DEFAULT_LANGUAGE, LANGUAGE_CHOICES
from core.models import TENANT_ISOLATION, TenantModel, TimeStampedModel


class Tenant(TimeStampedModel):
    """A business account. Visible only to itself (active tenant) and to its own active members."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    legal_name = models.CharField(max_length=200, blank=True)
    slug = models.SlugField(max_length=70, unique=True)
    template = models.CharField(max_length=30)
    business_kind = models.CharField(
        max_length=60, blank=True, default="", db_default="",
        help_text="What the owner runs, in their words, when it is not one of the templates (e.g. Cinema)",
    )
    status =models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    country = models.CharField(max_length=2, default="IN")
    currency = models.CharField(max_length=3, default="INR")
    timezone = models.CharField(max_length=40, default="Asia/Kolkata")
    default_language = models.CharField(max_length=5, choices=LANGUAGE_CHOICES, default=DEFAULT_LANGUAGE)
    vocabulary = models.JSONField(default=dict, blank=True, help_text="Overrides of the template's wording")
    trial_ends_at = models.DateTimeField(null=True, blank=True, help_text="Free trial end (default 14 days)")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    @classmethod
    def rls_policies(cls):
        return [
            (
                "tenant_self",
                'CREATE POLICY tenant_self ON "{table}" USING (id = app_tenant()) WITH CHECK (id = app_tenant())',
            ),
            (
                "tenant_member_read",
                'CREATE POLICY tenant_member_read ON "{table}" FOR SELECT USING (EXISTS ('
                'SELECT 1 FROM tenancy_membership m WHERE m.tenant_id = "{table}".id '
                "AND m.user_id = app_user() AND m.status = 'active'))",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Location(TenantModel):
    """An outlet or branch. GST is registered per state, so each location has its own GSTIN (spec M1)."""

    name = models.CharField(max_length=120)
    code = models.CharField(max_length=12, help_text="Short code used in invoice series, e.g. IND")
    address_line1 = models.CharField(max_length=200, blank=True)
    address_line2 = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=80)
    state_code = models.CharField(max_length=2, help_text="GST state code, e.g. 29 for Karnataka")
    pincode = models.CharField(max_length=6, blank=True)
    class GstScheme(models.TextChoices):
        REGULAR = "regular", "Regular (tax invoice)"
        COMPOSITION = "composition", "Composition (bill of supply)"
        UNREGISTERED = "unregistered", "Not registered for GST"

    gst_scheme = models.CharField(max_length=14, choices=GstScheme.choices, default=GstScheme.REGULAR)
    gstin = models.CharField(max_length=15, blank=True)
    fssai_number = models.CharField(max_length=14, blank=True, help_text="14-digit FSSAI licence; food businesses")
    phone = models.CharField(max_length=20, blank=True)
    timezone = models.CharField(max_length=40, default="Asia/Kolkata")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True,
                                   help_text="For clocking in from a phone: the shop's position")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    clock_radius_m = models.PositiveSmallIntegerField(default=100, help_text="How close a phone must be to clock in")
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "code"], name="uniq_location_code_per_tenant")]

    def __str__(self) -> str:
        return self.name


class Membership(TenantModel):
    """A person's role in one business. A person can belong to several businesses."""

    class Status(models.TextChoices):
        INVITED = "invited", "Invited"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    role = models.ForeignKey("access.Role", on_delete=models.PROTECT, related_name="memberships")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    title = models.CharField(max_length=80, blank=True, help_text="Shown on screens, e.g. Senior Stylist")
    all_locations = models.BooleanField(default=True)
    pin_hash = models.CharField(max_length=128, blank=True)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    joined_at = models.DateTimeField(default=timezone.now)

    class Meta(TenantModel.Meta):
        ordering = ["joined_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "user"], name="uniq_membership_per_tenant")]

    @classmethod
    def rls_policies(cls):
        # A signed-in person can always see their OWN memberships (to list and switch businesses).
        return [
            TENANT_ISOLATION,
            (
                "member_self_read",
                'CREATE POLICY member_self_read ON "{table}" FOR SELECT USING (user_id = app_user())',
            ),
        ]

    def location_ids(self) -> list:
        return list(MembershipLocation.objects.filter(membership=self).values_list("location_id", flat=True))


class MembershipLocation(TenantModel):
    """Which locations a member works at when they are not on all locations."""

    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="location_links")
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="member_links")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["membership", "location"], name="uniq_member_location")]


class TenantModule(TenantModel):
    """A switchable module for this business (spec §4.3). Core modules are always on and not stored."""

    key = models.CharField(max_length=40)
    enabled = models.BooleanField(default=False)

    class Meta(TenantModel.Meta):
        ordering = ["key"]
        constraints = [models.UniqueConstraint(fields=["tenant", "key"], name="uniq_module_per_tenant")]


class Device(TenantModel):
    """A shared counter device. Staff sign in on it with their PIN (spec §5)."""

    class Kind(models.TextChoices):
        COUNTER = "counter", "Counter"
        TABLET = "tablet", "Tablet"
        PHONE = "phone", "Phone"
        KITCHEN_DISPLAY = "kitchen_display", "Kitchen display"

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.COUNTER)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="devices")
    token_hash = models.CharField(max_length=64, unique=True)
    is_active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    registered_by = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["name"]
