from django.db import models

from core.models import TenantModel


class GooglePlace(TenantModel):
    """A location's Google listing: rating and the latest reviews, refreshed every few hours."""

    location = models.OneToOneField("tenancy.Location", on_delete=models.CASCADE, related_name="google_place")
    place_id = models.CharField(max_length=300)
    name = models.CharField(max_length=200, blank=True)
    maps_url = models.URLField(max_length=500, blank=True)
    rating = models.DecimalField(max_digits=2, decimal_places=1, null=True, blank=True)
    rating_count = models.PositiveIntegerField(default=0)
    reviews = models.JSONField(default=list, blank=True)
    hours = models.JSONField(default=list, blank=True)
    previous_rating = models.DecimalField(max_digits=2, decimal_places=1, null=True, blank=True)
    previous_count = models.PositiveIntegerField(null=True, blank=True)
    fetched_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.name} ({self.rating})"
