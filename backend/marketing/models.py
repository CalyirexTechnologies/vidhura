"""Offers and campaigns (spec M17). Every offer has a code, so a campaign's visits and revenue are measurable."""

from django.db import models
from django.db.models import JSONField, Value

from core.models import TenantModel


class Offer(TenantModel):
    class Kind(models.TextChoices):
        PERCENT = "percent"
        FLAT = "flat"

    class Source(models.TextChoices):
        MANUAL = "manual"
        AI_PROPOSAL = "ai_proposal"
        INFLUENCER = "influencer"

    code = models.CharField(max_length=20, help_text="What the customer shows at the counter, e.g. COMEBACK10")
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=7, choices=Kind.choices, default=Kind.PERCENT)
    value = models.PositiveIntegerField(help_text="Percent (10 = 10%) or flat paise")
    min_bill_paise = models.PositiveIntegerField(default=0)
    max_discount_paise = models.PositiveIntegerField(null=True, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    max_uses = models.PositiveIntegerField(null=True, blank=True)
    uses = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.MANUAL)
    proposal_id = models.UUIDField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "code"], name="uniq_offer_code_per_tenant")]

    def __str__(self) -> str:
        return self.code


class Campaign(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft"
        SENDING = "sending"  # approved; emails go out a few at a time, within the daily limit
        SENT = "sent"
        CANCELLED = "cancelled"

    name = models.CharField(max_length=120)
    channel = models.CharField(max_length=10, default="whatsapp")
    message = models.CharField(max_length=1000)
    subject = models.CharField(max_length=150, blank=True, help_text="Email subject (email campaigns)")
    offer = models.ForeignKey(Offer, null=True, blank=True, on_delete=models.SET_NULL, related_name="campaigns")
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.DRAFT)
    audience = models.CharField(max_length=20, blank=True, help_text="Which group it went to, e.g. slipping")
    audience_size = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    proposal_id = models.UUIDField(null=True, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    objective = models.CharField(max_length=300, blank=True, default="", db_default="", help_text="What the owner asked for, in their words")
    audience_params = models.JSONField(default=dict, blank=True, db_default=Value({}, JSONField()), help_text="e.g. {\"days\": 90} or {\"item\": id}")
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_fingerprint = models.CharField(max_length=64, blank=True, default="", db_default="", help_text="The exact email that was approved")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class EmailContact(TenantModel):
    """Someone who gave their email: at the counter, by scanning the table's menu code, or added by hand."""

    class Source(models.TextChoices):
        TABLE_SCAN = "table_scan", "Scanned the menu code"
        BILL = "bill", "At the counter"
        MANUAL = "manual", "Added by hand"

    email = models.EmailField()
    name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=16, blank=True)
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="email_contacts")
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.MANUAL)
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resource_name = models.CharField(max_length=60, blank=True, help_text="Table or chair they scanned at")
    opted_in = models.BooleanField(default=False, help_text="Said yes to offers by email")
    unsubscribed_at = models.DateTimeField(null=True, blank=True)
    last_emailed_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "email"], name="uniq_email_contact")]

    def __str__(self) -> str:
        return self.email


class CampaignRecipient(TenantModel):
    class Status(models.TextChoices):
        QUEUED = "queued"
        SENDING = "sending"
        SENT = "sent"  # email: accepted by the mail server (delivery isn't reported back over SMTP)
        HELD = "held"  # email isn't set up: kept as a preview, nothing went out
        FAILED = "failed"
        CANCELLED = "cancelled"  # skipped: unsubscribed, suppressed or no consent by the time it was their turn

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="recipients")
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="+")
    phone = models.CharField(max_length=16, blank=True)
    email = models.EmailField(blank=True)
    contact = models.ForeignKey(EmailContact, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.QUEUED)
    sent_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True, default="", db_default="")
    provider_id = models.CharField(max_length=200, blank=True, default="", db_default="", help_text="The email's Message-ID")
    clicked_at = models.DateTimeField(null=True, blank=True, help_text="First tap on the email's button")
    unsubscribed_at = models.DateTimeField(null=True, blank=True, help_text="Unsubscribed from this email")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["campaign", "customer"], name="uniq_campaign_recipient")]


class EmailSuppression(TenantModel):
    """Addresses offer emails never go to again: unsubscribed, bounced, complained, or added by hand."""

    class Reason(models.TextChoices):
        UNSUBSCRIBED = "unsubscribed"
        BOUNCED = "bounced"
        COMPLAINT = "complaint"
        MANUAL = "manual"

    email = models.EmailField()
    reason = models.CharField(max_length=12, choices=Reason.choices, default=Reason.MANUAL)
    note = models.CharField(max_length=200, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "email"], name="uniq_email_suppression")]

    def __str__(self) -> str:
        return self.email


class EmailSettings(TenantModel):
    """How offer emails go out: the daily limit (Gmail allows about 500 a day, Workspace about 2,000, for all mail
    from the account), the gap between emails, and the postal address every offer email carries."""

    daily_cap = models.PositiveIntegerField(default=400, help_text="Offer emails per 24 hours, at most")
    gap_seconds = models.PositiveSmallIntegerField(default=2, help_text="Pause between two offer emails")
    postal_address = models.CharField(max_length=300, blank=True, help_text="Shown in every offer email's footer")
    reply_to = models.EmailField(blank=True, help_text="Where replies go (empty: the sending account)")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_email_settings")]


class Post(TenantModel):
    """A social post made in the studio: caption, hashtags and an AI image, ready to post."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        POSTED = "posted"

    platform = models.CharField(max_length=10, default="instagram")
    caption = models.CharField(max_length=2200)
    hashtags = models.JSONField(default=list, blank=True)
    image_url = models.CharField(max_length=500, blank=True)
    image_prompt = models.CharField(max_length=2000, blank=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    posted_at = models.DateTimeField(null=True, blank=True)
    offer = models.ForeignKey(Offer, null=True, blank=True, on_delete=models.SET_NULL, related_name="posts")
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.caption[:40]


class Influencer(TenantModel):
    """A collaboration with a local creator: their code tracks the visits they bring."""

    class Status(models.TextChoices):
        PLANNED = "planned"
        POSTED = "posted"
        DONE = "done"

    name = models.CharField(max_length=120)
    handle = models.CharField(max_length=60, help_text="e.g. @bengalurufoodie")
    platform = models.CharField(max_length=12, default="instagram")
    followers = models.PositiveIntegerField(null=True, blank=True)
    fee_paise = models.PositiveBigIntegerField(default=0, help_text="Paid in cash or kind (food at cost)")
    offer = models.ForeignKey(Offer, null=True, blank=True, on_delete=models.SET_NULL, related_name="influencers")
    status = models.CharField(max_length=7, choices=Status.choices, default=Status.PLANNED)
    posted_on = models.DateField(null=True, blank=True)
    post_url = models.URLField(max_length=500, blank=True)
    note = models.CharField(max_length=300, blank=True)
    # How the post did: typed in, read from an insights screenshot by the AI, or fetched (YouTube).
    views = models.PositiveIntegerField(null=True, blank=True, help_text="Plays / views")
    reach = models.PositiveIntegerField(null=True, blank=True, help_text="Accounts reached")
    likes = models.PositiveIntegerField(null=True, blank=True)
    comments = models.PositiveIntegerField(null=True, blank=True)
    shares = models.PositiveIntegerField(null=True, blank=True)
    saves = models.PositiveIntegerField(null=True, blank=True)
    metrics_source = models.CharField(max_length=10, blank=True, help_text="typed | screenshot | youtube")
    metrics_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.handle
