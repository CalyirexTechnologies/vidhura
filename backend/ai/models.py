"""The AI Manager's proposals and briefs (spec §6.5, M9). The AI never changes data itself: it proposes, the owner applies."""

from django.db import models
from django.utils import timezone

from core.models import TenantModel


class Proposal(TenantModel):
    class Kind(models.TextChoices):
        PRICE_CHANGE = "price_change"
        WIN_BACK = "win_back"

    class Status(models.TextChoices):
        OPEN = "open"
        APPLIED = "applied"
        UNDONE = "undone"
        DISMISSED = "dismissed"
        EXPIRED = "expired"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    title = models.CharField(max_length=160)
    summary = models.CharField(max_length=500)
    evidence = models.JSONField(default=dict, help_text="The numbers behind the proposal, from tested report functions")
    impact_paise = models.BigIntegerField(default=0, help_text="Expected gain per month (an estimate; see evidence)")
    payload = models.JSONField(default=dict, help_text="Exactly what Apply will change")
    undo = models.JSONField(default=dict, blank=True)
    target_key = models.CharField(max_length=80, help_text="One open proposal per target, e.g. item:<id>")
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    decided_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class Brief(TenantModel):
    day = models.DateField()
    language = models.CharField(max_length=5, default="en")
    text = models.TextField()

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant", "day", "language"], name="uniq_brief_per_day")]


class PendingAction(TenantModel):
    """Something the AI was asked to do. It happens only when a person taps Confirm, with their own permissions."""

    class Kind(models.TextChoices):
        SOLD_OUT = "sold_out"
        TABLE_STATUS = "table_status"
        APPLY_PROPOSAL = "apply_proposal"
        ADD_TASK = "add_task"
        DRAFT_PO = "draft_po"
        HOLD_BILL = "hold_bill"
        SETTLE_BILL = "settle_bill"
        SEND_BILL = "send_bill"
        API_OPERATION = "api_operation"

    class Status(models.TextChoices):
        PENDING = "pending"
        DONE = "done"
        CANCELLED = "cancelled"
        FAILED = "failed"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    summary = models.CharField(max_length=200)
    params = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    result = models.CharField(max_length=300, blank=True)
    requested_by = models.ForeignKey("tenancy.Membership", null=True, on_delete=models.SET_NULL, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class Conversation(TenantModel):
    """One chat with Vidhura: typed or spoken on the Ask page, or one Focus mode visit. Only its own person sees it."""

    class Source(models.TextChoices):
        ASK = "ask"
        FOCUS = "focus"

    membership = models.ForeignKey("tenancy.Membership", on_delete=models.CASCADE, related_name="+",
                                   help_text="Whose conversation it is; nobody else sees it, owners included")
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.ASK)
    title = models.CharField(max_length=120, blank=True, help_text="The first question, cut short; the person can rename it")
    language = models.CharField(max_length=5, default="en")
    started_at = models.DateTimeField(default=timezone.now)
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    message_count = models.PositiveIntegerField(default=0)
    snippet = models.CharField(max_length=160, blank=True, help_text="The start of the latest message, for the list")

    class Meta(TenantModel.Meta):
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["tenant", "membership", "-updated_at"], name="ai_conv_person_recent")]


class ConversationMessage(TenantModel):
    class Role(models.TextChoices):
        USER = "user", "user"
        ASSISTANT = "assistant", "assistant"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    seq = models.PositiveIntegerField(default=0, help_text="Order within the conversation")
    role = models.CharField(max_length=10, choices=Role.choices)
    text = models.TextField(blank=True)
    card = models.JSONField(null=True, blank=True, help_text="A card or figure shown with it, in short: {kind, title}")
    audio = models.FileField(upload_to="voice/%Y%m/", blank=True,
                             help_text="The voice note, when it was spoken or read aloud (private: signed links only)")
    audio_seconds = models.FloatField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["seq", "created_at"]


class EntryDraft(TenantModel):
    """A record Vidhura prepared from what a person typed, said or uploaded. Saved only when they approve it."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        SAVED = "saved"
        DISCARDED = "discarded"

    batch = models.UUIDField(help_text="Drafts made from one message or upload")
    kind = models.CharField(max_length=20, help_text="expense, stock_purchase, menu_item, customer, ...")
    title = models.CharField(max_length=200)
    data = models.JSONField(default=dict, help_text="The form values (ids for references, paise for money)")
    note = models.CharField(max_length=300, blank=True, help_text="What the person should check")
    source = models.CharField(max_length=10, default="text", help_text="text | voice | file | chat")
    source_name = models.CharField(max_length=120, blank=True)
    file = models.FileField(upload_to="entries/%Y%m/", blank=True, help_text="The bill it came from, to attach")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    error = models.JSONField(default=dict, blank=True)
    result_id = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, on_delete=models.SET_NULL, related_name="+")
    decided_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class FocusWorkflow(TenantModel):
    """A job of several steps Vidhura is guiding one person through by voice (a bill through payment and sending, a
    new customer, a message, an expense, a task). Kept here so a reconnect carries on from the right step."""

    class Status(models.TextChoices):
        ACTIVE = "active"
        PAUSED = "paused"
        DONE = "done"
        CANCELLED = "cancelled"

    membership = models.ForeignKey("tenancy.Membership", on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20, help_text="bill, customer, message, expense, task, operation")
    goal = models.CharField(max_length=200, blank=True, help_text="What the person asked for, in their words")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    step = models.CharField(max_length=30, blank=True, help_text="The step it is on")
    slots = models.JSONField(default=dict, blank=True, help_text="What the person has told us so far")
    links = models.JSONField(default=dict, blank=True, help_text="Records it made or uses: customer, order, QR, ...")
    done_steps = models.JSONField(default=list, blank=True)
    note = models.CharField(max_length=300, blank=True, help_text="Why it was cancelled, or what happened last")

    class Meta(TenantModel.Meta):
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["tenant", "membership", "status"], name="ai_wf_person_status")]


class SuggestionMemory(TenantModel):
    """What one person was told about one thing Vidhura brought up unasked, and how they answered, so it isn't
    repeated (a reminder said "not now" to waits; one dismissed doesn't come back the same day)."""

    membership = models.ForeignKey("tenancy.Membership", on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=120, help_text="Which thing, e.g. held_bills:2026-11-22 or licence:<id>:<date>")
    state = models.CharField(max_length=10, default="shown",
                             help_text="shown | accepted | later | dismissed | not_today | done")
    times_shown = models.PositiveSmallIntegerField(default=0)
    shown_at = models.DateTimeField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    snoozed_until = models.DateTimeField(null=True, blank=True)
    hidden_on = models.DateField(null=True, blank=True, help_text="Not brought up again on this day")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant", "membership", "key"], name="uniq_suggestion_memory")]


class AssistantPreference(TenantModel):
    """How much this person wants Vidhura to bring things up unasked."""

    membership = models.ForeignKey("tenancy.Membership", on_delete=models.CASCADE, related_name="+")
    suggestions = models.CharField(max_length=12, default="normal", help_text="normal | urgent_only | off")
    until = models.DateTimeField(null=True, blank=True, help_text="When urgent-only or off ends (empty: until changed)")
    last_offered_at = models.DateTimeField(null=True, blank=True, help_text="The last suggestion brought up unasked")

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant", "membership"], name="uniq_assistant_preference")]
