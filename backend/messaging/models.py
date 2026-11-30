from django.db import models

from core.models import TenantModel


class EmailMessage(TenantModel):
    """Every email Vidhura sent (or kept as a preview while email isn't set up)."""

    to = models.EmailField()
    subject = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    html = models.TextField(blank=True)
    feature = models.CharField(max_length=40)
    status = models.CharField(max_length=10, help_text="sent | preview | failed")
    error = models.CharField(max_length=300, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class MessageTemplate(TenantModel):
    """A message the business sends to one customer at a time, on WhatsApp or by email, with {placeholders} filled
    from the customer's own record (messaging.compose). A few useful ones are added for every business."""

    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp"
        EMAIL = "email"
        BOTH = "both"

    class Purpose(models.TextChoices):
        TRANSACTIONAL = "transactional"  # bills, receipts, payment and appointment reminders: always allowed
        PROMOTIONAL = "promotional"  # offers: only to customers who said yes to offers

    key = models.CharField(max_length=30, blank=True, help_text="Set on the ones Vidhura adds (payment_reminder...)")
    name = models.CharField(max_length=80)
    channel = models.CharField(max_length=8, choices=Channel.choices, default=Channel.BOTH)
    purpose = models.CharField(max_length=13, choices=Purpose.choices, default=Purpose.TRANSACTIONAL)
    subject = models.CharField(max_length=200, blank=True, help_text="For email")
    body = models.TextField(max_length=2000)
    attach_bill = models.BooleanField(default=False, help_text="Attach the customer's latest bill (PDF)")
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "name"], name="uniq_message_template_name")]

    def __str__(self) -> str:
        return self.name


class CustomerMessage(TenantModel):
    """One message to one customer, exactly as sent, and what really happened to it. Never marked sent unless the
    provider took it: held back (allow-list, not set up) and failed are kept as they are."""

    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp"
        EMAIL = "email"

    class Status(models.TextChoices):
        QUEUED = "queued"  # WhatsApp has it but it hasn't left the phone yet (one clock)
        SENT = "sent"  # WhatsApp: reached WhatsApp's server (one tick). Email: accepted by the mail server
        DELIVERED = "delivered"  # WhatsApp: on the customer's phone (two ticks)
        READ = "read"  # WhatsApp: opened (blue ticks)
        FAILED = "failed"  # tried and refused (bridge down or not linked, SMTP error, WhatsApp error)
        HELD = "held"  # not tried on purpose (number not on the allow-list, email or WhatsApp not set up)

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="messages")
    channel = models.CharField(max_length=8, choices=Channel.choices)
    to = models.CharField(max_length=254, help_text="The exact number (E.164) or email address it went to")
    template = models.ForeignKey(MessageTemplate, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    template_name = models.CharField(max_length=80, blank=True)
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField(max_length=4000)
    attachments = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=9, choices=Status.choices)
    provider = models.CharField(max_length=20, blank=True, help_text="wppconnect | smtp")
    provider_id = models.CharField(max_length=200, blank=True)
    ack = models.SmallIntegerField(null=True, blank=True, help_text="WhatsApp's own ack level, as last seen")
    error = models.CharField(max_length=300, blank=True)
    sent_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    status_checked_at = models.DateTimeField(null=True, blank=True)
    allowlist_override = models.BooleanField(default=False, db_default=False,
                                             help_text="Sent to a number outside the WhatsApp allow-list because the "
                                                       "owner confirmed it")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "customer", "created_at"])]

    def __str__(self) -> str:
        return f"{self.get_channel_display()} to {self.to}: {self.status}"
