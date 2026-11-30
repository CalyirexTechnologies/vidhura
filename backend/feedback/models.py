"""What customers say after a visit. Happy customers are invited to post on Google; unhappy ones reach the owner."""

from django.db import models

from core.models import TenantModel


class Feedback(TenantModel):
    class Status(models.TextChoices):
        NEW = "new"
        SEEN = "seen"
        RESOLVED = "resolved"

    order = models.OneToOneField("sales.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="feedback")
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="feedback")
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    rating = models.PositiveSmallIntegerField()
    comment = models.CharField(max_length=1000, blank=True)
    went_to_google = models.BooleanField(default=False, help_text="Tapped through to post a Google review")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.NEW)
    reply = models.CharField(max_length=1000, blank=True, help_text="What the owner did or said")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=models.Q(rating__gte=1, rating__lte=5),
                                              name="feedback_rating_1_to_5")]

    def __str__(self) -> str:
        return f"{self.rating}★"
