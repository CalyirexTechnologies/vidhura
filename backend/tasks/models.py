"""To-do lists and checklists (spec M27)."""

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q

from core.models import TenantModel


class Checklist(TenantModel):
    """A reusable list: opening, closing, hourly rounds, weekly deep-clean, or cleanup between customers."""

    class Kind(models.TextChoices):
        OPENING = "opening"
        DURING = "during"
        CLOSING = "closing"
        PERIODIC = "periodic"
        CLEANUP = "cleanup"  # used by Resources & Turnover (M26) after each customer
        CUSTOM = "custom"

    class Recurrence(models.TextChoices):
        DAILY = "daily"
        WEEKLY = "weekly"
        MONTHLY = "monthly"
        ON_DEMAND = "on_demand"  # created by events (cleanup), not by the calendar

    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.CUSTOM)
    recurrence = models.CharField(max_length=10, choices=Recurrence.choices, default=Recurrence.DAILY)
    weekdays = ArrayField(models.PositiveSmallIntegerField(), default=list, blank=True, help_text="0=Mon … 6=Sun")
    day_of_month = models.PositiveSmallIntegerField(null=True, blank=True)
    due_time = models.TimeField(null=True, blank=True)
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                                 help_text="Empty means every location")
    assignee_role = models.ForeignKey("access.Role", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    assignee_member = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", help_text="A named person, instead of a role")
    grace_minutes = models.PositiveSmallIntegerField(default=30, help_text="Late after due time + this")
    proof_by = models.TimeField(null=True, blank=True,
                                help_text="Proof photos must be in by this time on the day; empty = due time + grace")
    needs_signoff = models.BooleanField(default=False, help_text="A manager checks and signs it off")
    resource_kind = models.CharField(max_length=12, blank=True, help_text="For cleanup lists: table, chair, station…")
    is_active = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]

    def __str__(self) -> str:
        return self.name


class ChecklistItem(TenantModel):
    checklist = models.ForeignKey(Checklist, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField(default=0)
    text = models.CharField(max_length=200)
    reading_label = models.CharField(max_length=60, blank=True, help_text="If set, a reading is required, e.g. 'Fridge °C'")
    help_text = models.CharField(max_length=200, blank=True, help_text="How to do it, shown under the item")
    reading_min = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                      help_text="Safe range: lowest allowed reading")
    reading_max = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    photo_required = models.BooleanField(default=False)
    critical = models.BooleanField(default=False, help_text="A problem here alerts the manager at once")

    class Meta(TenantModel.Meta):
        ordering = ["position"]

    def __str__(self) -> str:
        return self.text


class Task(TenantModel):
    """One thing to do today: a checklist run, a one-off task, or a cleanup after a customer."""

    class Kind(models.TextChoices):
        CHECKLIST = "checklist"
        ONE_OFF = "one_off"
        CLEANUP = "cleanup"
        SYSTEM = "system"

    class Status(models.TextChoices):
        OPEN = "open"
        DONE = "done"
        SKIPPED = "skipped"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    title = models.CharField(max_length=160)
    note = models.TextField(blank=True)
    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    checklist = models.ForeignKey(Checklist, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resource = models.ForeignKey("resources.Resource", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    run_date = models.DateField()
    due_at = models.DateTimeField(null=True, blank=True)
    priority = models.CharField(max_length=8, default="normal", choices=[("normal", "Normal"), ("high", "High")])
    assignee_role = models.ForeignKey("access.Role", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    assignee_member = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    done_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    done_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    grace_minutes = models.PositiveSmallIntegerField(default=30)
    late = models.BooleanField(default=False, help_text="Finished after the due time and grace")
    proof_by = models.DateTimeField(null=True, blank=True,
                                    help_text="Proof photos accepted until (from the checklist); empty = due time + grace")
    needs_signoff = models.BooleanField(default=False)
    signed_off_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+")
    signed_off_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["due_at", "title"]
        constraints = [
            # A checklist runs at most once per location per day, however often the list is opened.
            models.UniqueConstraint(fields=["checklist", "location", "run_date"], condition=Q(kind="checklist"),
                                    name="uniq_checklist_run_per_day"),
        ]
        indexes = [models.Index(fields=["tenant", "run_date"]), models.Index(fields=["tenant", "status"])]

    def __str__(self) -> str:
        return self.title


class TaskItem(TenantModel):
    """A copy of the checklist item at the time the task was made, so later edits never rewrite history."""

    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField(default=0)
    text = models.CharField(max_length=200)
    reading_label = models.CharField(max_length=60, blank=True)
    done = models.BooleanField(default=False)
    reading = models.CharField(max_length=60, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    help_text = models.CharField(max_length=200, blank=True, help_text="How to do it, shown under the item")
    reading_min = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                      help_text="Safe range: lowest allowed reading")
    reading_max = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    photo_required = models.BooleanField(default=False)
    critical = models.BooleanField(default=False, help_text="A problem here alerts the manager at once")
    photo = models.FileField(upload_to="tasks/%Y%m/", blank=True)
    photo_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", help_text="Who took the photo")
    photo_at = models.DateTimeField(null=True, blank=True)
    photo_late = models.BooleanField(default=False, help_text="Added after the proof deadline, by a manager")
    problem = models.BooleanField(default=False, help_text="Something was wrong (out of range, broken, missing)")
    problem_note = models.CharField(max_length=200, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["position"]

    def __str__(self) -> str:
        return self.text
