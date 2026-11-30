"""Daily targets shown on the home dashboard."""

from django.db import models
from django.db.models import JSONField, Q, Value

from core.models import TenantModel


class Target(TenantModel):
    """A daily sales target for one location, or for the whole business when location is empty."""

    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20, default="daily_sales")
    amount_paise = models.PositiveBigIntegerField()

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=["tenant", "location", "kind"], condition=Q(location__isnull=False),
                                    name="uniq_target_per_location"),
            models.UniqueConstraint(fields=["tenant", "kind"], condition=Q(location__isnull=True),
                                    name="uniq_target_whole_business"),
        ]


def default_digest_times() -> list[str]:
    return ["16:00", "20:00", "23:30"]


# What the end-of-day email can include (home/eod.py); the owner ticks the ones they want.
EOD_METRICS = {
    "sales": "Total sales, bills and average bill",
    "payments": "Payments received, by method",
    "dues": "Pending and overdue payments",
    "items": "Sales by service or product",
    "customers": "New customers",
    "adjustments": "Refunds, discounts and taxes",
    "comparison": "Compared with the day before",
    "observations": "Observations and follow-ups",
}


def default_email_metrics() -> list[str]:
    return list(EOD_METRICS)


class DigestSettings(TenantModel):
    """When the owner gets the day's report: on WhatsApp at `times`, and the full end-of-day report by email."""

    is_active = models.BooleanField(default=True)
    times = models.JSONField(default=default_digest_times, help_text="HH:MM, local time")
    email = models.EmailField(blank=True, help_text="Email the end-of-day report here")
    email_active = models.BooleanField(default=True, db_default=True, help_text="Send the end-of-day report by email every day")
    email_time = models.CharField(max_length=5, default="21:30", db_default="21:30", help_text="HH:MM, when the email goes out")
    timezone = models.CharField(max_length=40, blank=True, default="", db_default="", help_text="Empty: the business's own time zone")
    email_metrics = models.JSONField(default=default_email_metrics, db_default=Value(list(EOD_METRICS), JSONField()),
                                     help_text="Which sections the email includes")
    # The hourly store pulse (home/pulse.py): a short email on the hour, from pulse_start to pulse_end, local time.
    pulse_active = models.BooleanField(default=False, db_default=False,
                                       help_text="Email a store pulse every hour during business hours")
    pulse_start = models.PositiveSmallIntegerField(default=9, db_default=9, help_text="First pulse, hour 0-23")
    pulse_end = models.PositiveSmallIntegerField(default=22, db_default=22, help_text="Last pulse, hour 0-23")
    last_sent_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True, help_text="When the scheduler last looked at this business")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_digest_settings")]

    def __str__(self) -> str:
        return ", ".join(self.times)


class ReportDelivery(TenantModel):
    """One sending of the daily report (email or WhatsApp): what happened, how many tries, and the error if any.
    A scheduled report is recorded once per day and time slot (the unique constraint), so it can never go twice."""

    class Status(models.TextChoices):
        SENDING = "sending"
        SENT = "sent"  # accepted by the mail server (email) or handed to WhatsApp
        HELD = "held"  # email or WhatsApp isn't set up: kept as a preview, nothing went out
        RETRY = "retry"  # failed; tried again later
        FAILED = "failed"  # failed after every try

    class Trigger(models.TextChoices):
        SCHEDULE = "schedule"
        MANUAL = "manual"

    channel = models.CharField(max_length=10, default="email")
    trigger = models.CharField(max_length=10, choices=Trigger.choices, default=Trigger.SCHEDULE)
    report_date = models.DateField()
    slot = models.CharField(max_length=5, blank=True, help_text="The HH:MM it was scheduled for")  # channel "pulse": HH:00
    to = models.CharField(max_length=254, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.SENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)
    summary = models.CharField(max_length=200, blank=True)
    requested_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "channel", "report_date", "slot"],
                                               condition=Q(trigger="schedule"), name="uniq_scheduled_report")]
