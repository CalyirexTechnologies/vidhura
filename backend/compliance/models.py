"""Licences, registrations and certificates the business renews (FSSAI, trade licence, fire NOC, insurance...)."""

from datetime import date

from django.db import models
from django.utils import timezone

from core.models import TenantModel

from . import catalogue


class Licence(TenantModel):
    """One licence or certificate, for one outlet or the whole business, and when it runs out.

    While it is inside its reminder window (expires_on - remind_days_before <= today) there is exactly one open
    renewal task for it on To-do (`task`); a new expiry date closes that task.
    """

    class Status(models.TextChoices):
        OK = "ok"
        EXPIRING = "expiring"
        EXPIRED = "expired"

    kind = models.CharField(max_length=40, default=catalogue.CUSTOM, help_text="A key from compliance/catalogue.py")
    name = models.CharField(max_length=120, blank=True, help_text="Its own name; empty = the catalogue's")
    number = models.CharField(max_length=60, blank=True)
    issued_by = models.CharField(max_length=120, blank=True)
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                                 help_text="Empty means the whole business")
    issued_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True, help_text="Empty only for kinds that never expire (GST)")
    remind_days_before = models.PositiveSmallIntegerField(default=30)
    document = models.FileField(upload_to="licences/%Y%m/", blank=True)
    note = models.TextField(blank=True)
    renewed_at = models.DateTimeField(null=True, blank=True)
    task = models.ForeignKey("tasks.Task", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                             help_text="The renewal task on To-do for the current expiry date")

    class Meta(TenantModel.Meta):
        ordering = ["expires_on", "kind", "name"]
        indexes = [models.Index(fields=["tenant", "expires_on"])]

    def __str__(self) -> str:
        return self.label

    @property
    def label(self) -> str:
        return self.name or catalogue.get(self.kind).label

    def remind_from(self) -> date | None:
        if self.expires_on is None:
            return None
        return date.fromordinal(self.expires_on.toordinal() - self.remind_days_before)

    def days_left(self, today: date | None = None) -> int | None:
        if self.expires_on is None:
            return None
        return (self.expires_on - (today or timezone.localdate())).days

    def status(self, today: date | None = None) -> str:
        today = today or timezone.localdate()
        if self.expires_on is None:
            return self.Status.OK
        if self.expires_on < today:
            return self.Status.EXPIRED
        if self.remind_from() <= today:
            return self.Status.EXPIRING
        return self.Status.OK

    def in_window(self, today: date | None = None) -> bool:
        """Time to renew: inside the reminder window, or already expired."""
        return self.status(today) != self.Status.OK
