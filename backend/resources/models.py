"""Floors, the tables, chairs, stations and rooms on them, the party seated at each, and the cleaning cycle
between customers (spec M26)."""

from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import TenantModel


class Floor(TenantModel):
    """A floor or section of a place: Ground floor, Terrace, Family hall. Tables sit on a floor."""

    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=60)
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]
        constraints = [models.UniqueConstraint(fields=["location", "name"], condition=Q(is_active=True),
                                               name="uniq_live_floor_name_per_location")]

    def __str__(self) -> str:
        return self.name


class Resource(TenantModel):
    class Kind(models.TextChoices):
        TABLE = "table"
        CHAIR = "chair"
        STATION = "station"
        ROOM = "room"
        BED = "bed"
        BAY = "bay"
        OTHER = "other"

    class Status(models.TextChoices):
        READY = "ready"
        IN_USE = "in_use"
        NEEDS_CLEANING = "needs_cleaning"
        CLEANING = "cleaning"

    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=60)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.OTHER)
    capacity = models.PositiveSmallIntegerField(default=1)
    cleanup_minutes = models.PositiveSmallIntegerField(default=5)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.READY)
    status_since = models.DateTimeField(default=timezone.now)
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    floor = models.ForeignKey(Floor, null=True, blank=True, on_delete=models.SET_NULL, related_name="resources")
    # The party seated here now (cleared when they leave).
    guests = models.PositiveSmallIntegerField(default=0, help_text="People seated now")
    seated_at = models.DateTimeField(null=True, blank=True)
    waiter = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+")
    joined_to = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="joined",
                                  help_text="Pushed together with this table for a bigger group")

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]
        constraints = [models.UniqueConstraint(fields=["location", "name"], name="uniq_resource_name_per_location")]

    def __str__(self) -> str:
        return self.name


class ResourceEvent(TenantModel):
    """Every status change: the turnaround history and the hygiene record."""

    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="events")
    from_status = models.CharField(max_length=16)
    to_status = models.CharField(max_length=16)
    by_member = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    override = models.BooleanField(default=False)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.resource_id}: {self.from_status} → {self.to_status}"
