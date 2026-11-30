"""A self-hosted CCTV recorder running Frigate (e.g. on an NVIDIA Jetson at the outlet) tells us when a person is in a
table's zone. Its person events become table visits: sat, party size, first staff approach, left, and the turnover to
the next party. Lined up with the bills on the same table, they give service timings (sat → order → food → bill).

Frigate tracks anonymous objects. Nobody is identified and no face recognition is used: an event is a time span and the
zones it touched, nothing more. No frame is stored here; the live frame is passed through to the screen and dropped.

A trial camera (e.g. the owner's own porch while testing) is labelled "Trial camera" everywhere and kept out of the
business's service averages unless asked for.
"""

from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models

from core.models import TenantModel

from . import rules

FRIGATE_NAME = RegexValidator(r"^[A-Za-z0-9_-]{1,64}$", "Frigate camera names are letters, digits, _ and -.")


class FrigateCamera(TenantModel):
    class Audience(models.TextChoices):  # the same choices as a Cameras-screen camera
        OWNER = "owner", "Owner only"
        MANAGERS = "managers", "Owner and managers"
        TEAM = "team", "Everyone at work"

    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=60, help_text="What people call it, e.g. 'Sit-out'")
    frigate_camera = models.CharField(max_length=64, validators=[FRIGATE_NAME],
                                      help_text="The camera's name in Frigate's config, e.g. 'sitout_cam'")
    cctv_camera = models.ForeignKey("cctv.Camera", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                    help_text="The same camera on the Cameras screen, if it is there too")
    is_trial = models.BooleanField(default=True, help_text="A trial camera: its visits are labelled 'Trial camera' "
                                                           "and kept out of the service averages unless asked for")
    audience = models.CharField(max_length=8, choices=Audience.choices, default=Audience.MANAGERS,
                                help_text="Who sees this camera, its live frame and its visits")
    guest_min_s = models.PositiveSmallIntegerField(
        default=rules.GUEST_MIN_S, validators=[MinValueValidator(5), MaxValueValidator(900)],
        help_text="Seconds at the table before a person counts as a guest (60; lower it for a demo)")
    join_gap_s = models.PositiveSmallIntegerField(
        default=rules.JOIN_GAP_S, validators=[MinValueValidator(0), MaxValueValidator(600)],
        help_text="Guests less than this many seconds apart are one party (30)")
    approach_min_s = models.PositiveSmallIntegerField(
        default=rules.APPROACH_MIN_S, validators=[MinValueValidator(1), MaxValueValidator(120)],
        help_text="A shorter stay of at least this many seconds while a party is seated is a staff approach (3)")
    settle_s = models.PositiveSmallIntegerField(
        default=rules.SETTLE_S, validators=[MinValueValidator(0), MaxValueValidator(300)],
        help_text="Approaches count from this many seconds after the party sat (5)")
    is_active = models.BooleanField(default=True)
    # Kept up to date by `manage.py run_frigate`.
    last_poll_at = models.DateTimeField(null=True, blank=True)
    last_ok_at = models.DateTimeField(null=True, blank=True, help_text="Last time Frigate answered")
    last_error = models.CharField(max_length=300, blank=True)
    frigate_version = models.CharField(max_length=40, blank=True)
    camera_fps = models.FloatField(null=True, blank=True)
    detect_enabled = models.BooleanField(null=True, blank=True,
                                         help_text="Frigate is detecting people on this camera (no detection: no visits)")
    known_zones = models.JSONField(default=list, blank=True, help_text="Zone names in Frigate's config for this camera")
    events_cursor = models.DateTimeField(null=True, blank=True, help_text="Start of the newest event fetched")

    class Meta(TenantModel.Meta):
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "frigate_camera"], name="uniq_frigate_camera")]

    def __str__(self) -> str:
        return self.name

    def rules_for(self, zone: str) -> rules.Rules:
        return rules.Rules(guest_min_s=self.guest_min_s, approach_min_s=self.approach_min_s,
                           join_gap_s=self.join_gap_s, settle_s=self.settle_s, zone=zone)


class FrigateZone(TenantModel):
    """One Frigate zone on a camera, and the table (or chair, room) it watches."""

    camera = models.ForeignKey(FrigateCamera, on_delete=models.CASCADE, related_name="zones")
    zone = models.CharField(max_length=64, validators=[FRIGATE_NAME])
    resource = models.ForeignKey("resources.Resource", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", help_text="The table this zone watches")

    class Meta(TenantModel.Meta):
        ordering = ["zone"]
        constraints = [models.UniqueConstraint(fields=["camera", "zone"], name="uniq_frigate_zone_per_camera")]

    def __str__(self) -> str:
        return f"{self.camera_id}:{self.zone}"


class FrigateEvent(TenantModel):
    """A person event as Frigate reported it: a time span and the zones it touched. No picture, no identity."""

    camera = models.ForeignKey(FrigateCamera, on_delete=models.CASCADE, related_name="events")
    event_id = models.CharField(max_length=64)
    label = models.CharField(max_length=20, default="person")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True, help_text="Empty while Frigate is still tracking it")
    zones = models.JSONField(default=list, blank=True)
    seen_at = models.DateTimeField(help_text="Last time Frigate listed it")
    is_fake = models.BooleanField(default=False, help_text="Injected by the dev-only demo command, never from Frigate")

    class Meta(TenantModel.Meta):
        ordering = ["started_at"]
        constraints = [models.UniqueConstraint(fields=["camera", "event_id"], name="uniq_frigate_event")]
        indexes = [models.Index(fields=["tenant", "camera", "started_at"])]

    def __str__(self) -> str:
        return self.event_id


class TableVisit(TenantModel):
    """One party at one table, worked out from the person events (vision/rules.py). Recomputed as events arrive."""

    camera = models.ForeignKey(FrigateCamera, on_delete=models.CASCADE, related_name="visits")
    zone = models.CharField(max_length=64)
    resource = models.ForeignKey("resources.Resource", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    started_at = models.DateTimeField(help_text="The first guest was seen")
    ended_at = models.DateTimeField(null=True, blank=True, help_text="The last guest left (empty while seated)")
    party_size = models.PositiveSmallIntegerField(default=1, help_text="Most people at the table at once")
    approaches = models.PositiveSmallIntegerField(default=0, help_text="Short stays at the table while seated (staff)")
    first_approach_at = models.DateTimeField(null=True, blank=True)
    turnaround_s = models.PositiveIntegerField(null=True, blank=True,
                                               help_text="Seconds the table stood free before this party sat")
    source_event_ids = models.JSONField(default=list, blank=True, help_text="Frigate event ids of the guests")
    approach_event_ids = models.JSONField(default=list, blank=True)
    is_trial = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["tenant", "camera", "zone", "started_at"]),
                   models.Index(fields=["tenant", "resource", "started_at"])]

    def __str__(self) -> str:
        return f"{self.zone} {self.started_at:%H:%M}"
