"""Ads the customer sees while their bill is made (the customer screen), at the bottom of the printed bill and on
the bill they get on WhatsApp or email: the business's own promotions, and partner brands who pay to be there."""

from django.db import models

from core.models import TenantModel

SLOTS = ("customer_screen", "receipt", "ebill")
CATEGORIES = ("food", "drinks", "fitness", "beauty", "education", "finance", "retail", "services", "events", "other")


class Ad(TenantModel):
    class Kind(models.TextChoices):
        OWN = "own", "Our own"
        PARTNER = "partner", "Partner brand"

    class Status(models.TextChoices):
        PENDING = "pending"  # a partner's ad waiting for the owner's yes
        LIVE = "live"
        PAUSED = "paused"
        REJECTED = "rejected"

    class Pay(models.TextChoices):
        FREE = "free"
        PER_1000_VIEWS = "per_1000_views", "Per 1,000 views"
        PER_MONTH = "per_month", "Per month"

    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.OWN)
    advertiser = models.CharField(max_length=120, blank=True)
    advertiser_contact = models.CharField(max_length=120, blank=True)
    title = models.CharField(max_length=60)
    body = models.CharField(max_length=160, blank=True)
    cta = models.CharField(max_length=30, blank=True, help_text="e.g. 'Show this at the counter'")
    code = models.CharField(max_length=20, blank=True, help_text="An offer code, if any")
    url = models.URLField(blank=True)
    image = models.FileField(upload_to="ads/", blank=True)
    slots = models.JSONField(default=list, help_text="customer_screen, receipt, ebill")
    category = models.CharField(max_length=12, default="other")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.LIVE)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    pay = models.CharField(max_length=16, choices=Pay.choices, default=Pay.FREE)
    rate_paise = models.PositiveIntegerField(default=0, help_text="Per 1,000 views, or per month")
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.title


class AdStat(TenantModel):
    """Views per ad, per day, per place it showed."""

    ad = models.ForeignKey(Ad, on_delete=models.CASCADE, related_name="stats")
    day = models.DateField()
    slot = models.CharField(max_length=16)
    views = models.PositiveIntegerField(default=0)

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["ad", "day", "slot"], name="uniq_ad_stat")]


class AdSettings(TenantModel):
    enabled = models.BooleanField(default=True)
    partners = models.BooleanField(default=True, help_text="Allow partner brands, not only our own promotions")
    blocked = models.JSONField(default=list, help_text="Categories never shown, e.g. competitors")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_ad_settings")]
