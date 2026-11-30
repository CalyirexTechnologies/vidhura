"""Loyalty points: earned on every paid bill, redeemed at the till as a discount. The ledger is insert-only."""

from django.db import models

from core.models import TenantModel


class Program(TenantModel):
    is_active = models.BooleanField(default=False)
    points_per_100 = models.DecimalField(max_digits=6, decimal_places=2, default=5,
                                         help_text="Points earned for every ₹100 spent (after discounts)")
    point_value_paise = models.PositiveIntegerField(default=50, help_text="What one point is worth when redeemed")
    min_redeem_points = models.PositiveIntegerField(default=100)
    max_redeem_pct = models.PositiveSmallIntegerField(default=50, help_text="Points can pay at most this % of a bill")
    welcome_points = models.PositiveIntegerField(default=0, help_text="Given on a customer's first bill")
    birthday_points = models.PositiveIntegerField(default=0, help_text="Given in the customer's birthday week")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_loyalty_program")]

    def __str__(self) -> str:
        return f"{self.points_per_100} points per ₹100"


class Entry(TenantModel):
    class Kind(models.TextChoices):
        EARN = "earn"
        REDEEM = "redeem"
        WELCOME = "welcome"
        BIRTHDAY = "birthday"
        ADJUST = "adjust"
        REVERSAL = "reversal"

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="loyalty_entries")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    points = models.IntegerField()
    order = models.ForeignKey("sales.Order", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "customer"])]
        constraints = [models.CheckConstraint(
            name="loyalty_entry_sign",
            condition=(models.Q(kind__in=["earn", "welcome", "birthday"], points__gt=0)
                       | models.Q(kind="redeem", points__lt=0) | models.Q(kind__in=["adjust", "reversal"])))]

    def __str__(self) -> str:
        return f"{self.kind} {self.points}"
