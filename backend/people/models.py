"""People (spec M2): shifts (the rota), clocking in and out, and leave."""

from django.db import models

from core.models import TenantModel


class PeopleSettings(TenantModel):
    """One row per business."""

    grace_minutes = models.PositiveSmallIntegerField(default=10, help_text="Late only after this many minutes")
    not_in_after_minutes = models.PositiveSmallIntegerField(default=30, help_text="Alert when nobody has clocked in")
    selfie_required = models.BooleanField(default=True, help_text="A selfie when clocking in from a phone")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_people_settings_per_tenant")]


class Shift(TenantModel):
    """One planned shift on the rota."""

    membership = models.ForeignKey("tenancy.Membership", on_delete=models.CASCADE, related_name="shifts")
    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    day = models.DateField()
    start = models.TimeField()
    end = models.TimeField()
    note = models.CharField(max_length=120, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["day", "start"]
        constraints = [models.UniqueConstraint(fields=["tenant", "membership", "day", "start"], name="uniq_shift")]


class ClockEvent(TenantModel):
    class Kind(models.TextChoices):
        IN = "in"
        OUT = "out"

    class Source(models.TextChoices):
        PHONE = "phone"  # the person's own phone, inside the shop's geofence
        COUNTER = "counter"  # the shop's tablet, signed in with their PIN

    membership = models.ForeignKey("tenancy.Membership", on_delete=models.CASCADE, related_name="clock_events")
    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=3, choices=Kind.choices)
    at = models.DateTimeField()
    source = models.CharField(max_length=8, choices=Source.choices)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    distance_m = models.PositiveIntegerField(null=True, blank=True)
    selfie = models.TextField(blank=True, help_text="Small JPEG data URL, taken with consent")
    note = models.CharField(max_length=200, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["at"]


class LeaveType(TenantModel):
    name = models.CharField(max_length=60)
    days_per_year = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    paid = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class LeaveRequest(TenantModel):
    class Status(models.TextChoices):
        REQUESTED = "requested"
        APPROVED = "approved"
        REJECTED = "rejected"
        CANCELLED = "cancelled"

    membership = models.ForeignKey("tenancy.Membership", on_delete=models.CASCADE, related_name="leave_requests")
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="requests")
    start_date = models.DateField()
    end_date = models.DateField()
    half_day = models.BooleanField(default=False)
    reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.REQUESTED)
    decided_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-start_date"]

    @property
    def days(self) -> float:
        if self.half_day:
            return 0.5
        return float((self.end_date - self.start_date).days + 1)


class PayProfile(TenantModel):
    """How a person is paid: a monthly salary, a day rate or an hourly rate."""

    class Basis(models.TextChoices):
        MONTHLY = "monthly"
        DAILY = "daily"
        HOURLY = "hourly"

    membership = models.OneToOneField("tenancy.Membership", on_delete=models.CASCADE, related_name="pay")
    basis = models.CharField(max_length=7, choices=Basis.choices, default=Basis.MONTHLY)
    amount_paise = models.PositiveBigIntegerField(help_text="The monthly salary, the day rate or the hourly rate")
    working_days = models.PositiveSmallIntegerField(default=26, help_text="Monthly salary: days in a full month")
    commission_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0,
                                         help_text="Commission on the services they do, % of the service value")

    def __str__(self) -> str:
        return f"{self.basis} {self.amount_paise}"
