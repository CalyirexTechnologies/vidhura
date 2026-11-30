"""What every paid action cost us (spec §18). Append-only; see migration 0002."""

import uuid

from django.conf import settings
from django.db import models

from core.models import TenantModel

# Tenant-attributed events are visible only inside that tenant. Platform-level events (no tenant,
# e.g. an OTP before anyone has a business) are visible only when no tenant is active.
COST_EVENT_POLICY = (
    "tenant_or_platform",
    'CREATE POLICY tenant_or_platform ON "{table}" '
    "USING (tenant_id = app_tenant() OR (tenant_id IS NULL AND app_tenant() IS NULL)) "
    "WITH CHECK (tenant_id = app_tenant() OR (tenant_id IS NULL AND app_tenant() IS NULL))",
)


class CostEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    membership_id = models.UUIDField(null=True, blank=True)
    location_id = models.UUIDField(null=True, blank=True)

    feature = models.CharField(max_length=60, help_text="e.g. auth.otp, ai.chat, voice.tts, whatsapp.marketing")
    module = models.CharField(max_length=30, blank=True, help_text="Spec module key, e.g. marketing")
    provider = models.CharField(max_length=30, help_text="e.g. bedrock, sarvam, elevenlabs, msg91")
    sku = models.CharField(max_length=80, help_text="Model id or product, e.g. us.anthropic.claude-sonnet-5-5")
    quantities = models.JSONField(help_text='Units used, e.g. {"input_tokens": 1200, "output_tokens": 300}')

    currency = models.CharField(max_length=3, help_text="Currency the provider bills in")
    cost_native_micros = models.BigIntegerField(help_text="Cost in that currency x 1,000,000")
    fx_to_inr = models.DecimalField(max_digits=12, decimal_places=6)
    cost_inr_paise = models.BigIntegerField()

    price_version = models.CharField(max_length=40)
    price_verified = models.BooleanField(help_text="False while the price is a placeholder not yet checked against invoices")
    simulated = models.BooleanField(default=False, help_text="Dev or dry run: nothing was actually charged")
    request_id = models.CharField(max_length=36, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "-created_at"]),
            models.Index(fields=["feature", "-created_at"]),
            models.Index(fields=["provider", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.feature} via {self.provider}: {self.cost_inr_paise} paise"

    @classmethod
    def rls_policies(cls):
        return [COST_EVENT_POLICY]


class CreditAccount(TenantModel):
    """A business's credit balance. Clients only ever see credits, never our costs (spec §18).

    Amounts are stored in milli-credits (1 credit = 1000) so fractional usage adds up exactly.
    """

    balance_milli = models.BigIntegerField(default=0)
    monthly_allowance_milli = models.BigIntegerField(default=0)

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_credit_account_per_tenant")]


class CreditEntry(TenantModel):
    """Append-only credit ledger (see migration 0002). A 'consume' entry links to the cost event behind it."""

    class Kind(models.TextChoices):
        GRANT = "grant"  # plan allowance or trial
        PURCHASE = "purchase"  # top-up pack
        CONSUME = "consume"  # a paid action used credits
        REFUND = "refund"
        ADJUST = "adjust"
        EXPIRE = "expire"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount_milli = models.BigIntegerField(help_text="Positive adds credits, negative uses them")
    balance_after_milli = models.BigIntegerField()
    feature = models.CharField(max_length=60, blank=True)
    quantities = models.JSONField(null=True, blank=True)
    cost_event = models.ForeignKey(CostEvent, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    rate_version = models.CharField(max_length=40, blank=True)
    simulated = models.BooleanField(default=False)
    note = models.CharField(max_length=200, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "-created_at"]), models.Index(fields=["tenant", "feature"])]


class Budget(TenantModel):
    """Monthly spend limit for one feature in one business (enforced from Phase 4)."""

    feature = models.CharField(max_length=60)
    monthly_limit_inr_paise = models.BigIntegerField()
    warn_at_percent = models.PositiveSmallIntegerField(default=80)
    hard_stop = models.BooleanField(default=False, help_text="Stop the feature at 100% instead of asking the owner")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant", "feature"], name="uniq_budget_per_feature")]


class CreditPurchase(TenantModel):
    """A credit pack bought by UPI. Credits are added once, when the payment is confirmed."""

    class Status(models.TextChoices):
        PENDING = "pending"
        PAID = "paid"
        FAILED = "failed"
        EXPIRED = "expired"
        CANCELLED = "cancelled"

    pack = models.CharField(max_length=20)
    credits = models.PositiveIntegerField()
    price_paise = models.PositiveIntegerField()
    gst_paise = models.PositiveIntegerField()
    amount_paise = models.PositiveIntegerField(help_text="What is paid, with GST")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    gateway_order_id = models.CharField(max_length=60, unique=True)
    gateway_payment_id = models.CharField(max_length=60, blank=True)
    bank_reference = models.CharField(max_length=60, blank=True)
    qr = models.TextField(blank=True)
    note = models.CharField(max_length=200, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    credited_at = models.DateTimeField(null=True, blank=True)
    invoice_number = models.CharField(max_length=30, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
