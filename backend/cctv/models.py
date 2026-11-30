"""Floor intelligence: a camera (any CCTV, a phone, a shared screen, a test video) sends a frame; the AI says what it sees.

What the AI found is kept (tables to clean, queues, hygiene, safety, dress-code rule breaks). A frame is kept only when
it shows a rule break, as the alert's evidence, for a few days; every other frame is read and thrown away. Nobody is
identified: people are described only by where they are and what they wear.

Test feeds (demo footage, a looping video) are kept apart from real ones: their checks and alerts are marked is_test and
never move tables, make to-dos, reach Home, the daily report, the AI's answers or any notification.
"""

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import TenantModel

MIN_INTERVAL_SEC, MAX_INTERVAL_SEC, TEST_INTERVAL_SEC = 10, 600, 20


class Camera(TenantModel):
    class Area(models.TextChoices):
        TABLES = "tables", "Tables / seating"
        KITCHEN = "kitchen"
        COUNTER = "counter", "Counter / billing"
        ENTRANCE = "entrance", "Entrance / queue"
        CHAIRS = "chairs", "Salon chairs / stations"
        STORE = "store", "Store room / shelves"
        OTHER = "other"

    class Audience(models.TextChoices):
        OWNER = "owner", "Owner only"  # e.g. the cash counter, the office
        MANAGERS = "managers", "Owner and managers"
        TEAM = "team", "Everyone at work"  # e.g. tables to clean, kitchen hygiene

    class FeedKind(models.TextChoices):
        LIVE = "live", "Live camera"
        TEST = "test", "Test feed (demo footage)"

    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=60)
    area = models.CharField(max_length=10, choices=Area.choices, default=Area.TABLES)
    feed_kind = models.CharField(max_length=4, choices=FeedKind.choices, default=FeedKind.LIVE,
                                 help_text="live: a real camera. test: demo footage (a looping video or a shared "
                                           "tab); its checks and alerts are marked test and never reach Home, "
                                           "to-dos, reports or the AI's answers")
    check_every_sec = models.PositiveIntegerField(
        default=300, validators=[MinValueValidator(MIN_INTERVAL_SEC), MaxValueValidator(MAX_INTERVAL_SEC)],
        help_text="How often the camera page sends a frame, in seconds (10 to 600)")
    audience = models.CharField(max_length=8, choices=Audience.choices, default=Audience.MANAGERS,
                                help_text="Who sees this camera and its alerts")
    dress_code = models.JSONField(default=dict, blank=True,
                                  help_text="Dress-code and hygiene rules: gloves, uniform, hair_covered, mask, "
                                            "no_jewellery")
    rules = models.CharField(max_length=300, blank=True,
                             help_text="Other rules to watch for, in plain words, e.g. 'no phones at the prep counter'")
    alert_confidence = models.FloatField(default=0.6, validators=[MinValueValidator(0.3), MaxValueValidator(0.95)],
                                         help_text="Only rule breaks the AI is at least this sure of (0.3 to 0.95) "
                                                   "become alerts")
    repeat_after_min = models.PositiveSmallIntegerField(
        default=5, validators=[MinValueValidator(1), MaxValueValidator(120)],
        help_text="The same rule on this camera is not raised again within this many minutes")
    keep_evidence_days = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(90)],
        help_text="Days to keep alert screenshots (empty: 7 for live cameras, 1 for test feeds)")
    test_video = models.FileField(upload_to="cctv/videos/%Y%m/", blank=True,
                                  help_text="A test video played on loop as this camera (private: signed links only)")
    is_active = models.BooleanField(default=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def is_test(self) -> bool:
        return self.feed_kind == self.FeedKind.TEST or bool(self.test_video)

    @property
    def evidence_days(self) -> int:
        return self.keep_evidence_days or (1 if self.is_test else 7)


class Check(TenantModel):
    camera = models.ForeignKey(Camera, on_delete=models.CASCADE, related_name="checks")
    summary = models.CharField(max_length=400)
    people = models.PositiveSmallIntegerField(null=True, blank=True)
    queue = models.PositiveSmallIntegerField(null=True, blank=True)
    tables = models.JSONField(default=list, blank=True, help_text="[{name, state}] as seen")
    issues = models.JSONField(default=list, blank=True, help_text="[{kind, severity, detail}]")
    violations = models.JSONField(default=list, blank=True,
                                  help_text="[{rule, person, detail, confidence, severity, box}] dress-code and "
                                            "hygiene rule breaks the AI saw (people described by place and clothing)")
    actions = models.JSONField(default=list, blank=True, help_text="What changed because of this check")
    is_test = models.BooleanField(default=False, help_text="From a test feed: never reaches Home, to-dos or reports")
    frame = models.FileField(upload_to="cctv/frames/%Y%m/", blank=True,
                             help_text="Kept only when the frame shows a rule break, for a few days (private)")
    loop_position_sec = models.FloatField(null=True, blank=True, help_text="Where in the test video the frame was")
    by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "camera", "created_at"])]

    def __str__(self) -> str:
        return self.summary[:60]


class Alert(TenantModel):
    """One dress-code or hygiene rule break the AI was sure enough of, with the frame it was seen in."""

    class Rule(models.TextChoices):
        # Labels name the break, as alerts, to-dos and the AI's answers say it ("No gloves: person at the counter").
        GLOVES = "gloves", "No gloves"
        UNIFORM = "uniform", "Not in uniform"
        HAIR = "hair", "Hair not covered"
        MASK = "mask", "No mask"
        JEWELLERY = "jewellery", "Jewellery or watch"
        OTHER = "other", "Other rule broken"

    class Severity(models.TextChoices):  # labels of its own, so the API schema gives it its own enum name
        LOW = "low", "Minor"
        MEDIUM = "medium", "Look soon"
        HIGH = "high", "Urgent"

    class Status(models.TextChoices):
        OPEN = "open"
        ACKNOWLEDGED = "acknowledged"
        FALSE_ALARM = "false_alarm", "False alarm"

    camera = models.ForeignKey(Camera, on_delete=models.CASCADE, related_name="alerts")
    check_ref = models.ForeignKey(Check, null=True, blank=True, on_delete=models.SET_NULL, related_name="alerts",
                                  db_column="check_id")
    rule = models.CharField(max_length=10, choices=Rule.choices)
    person = models.CharField(max_length=160, help_text="Where the person is and what they wear; never who they are")
    detail = models.CharField(max_length=240)
    confidence = models.FloatField()
    severity = models.CharField(max_length=6, choices=Severity.choices, default=Severity.MEDIUM)
    box = models.JSONField(null=True, blank=True, help_text="{x, y, w, h} as fractions of the frame, if the AI gave one")
    loop_position_sec = models.FloatField(null=True, blank=True)
    is_test = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    decided_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    task = models.ForeignKey("tasks.Task", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "camera", "rule", "created_at"]),
                   models.Index(fields=["tenant", "is_test", "created_at"])]

    def __str__(self) -> str:
        return f"{self.get_rule_display()}: {self.person}"[:80]
