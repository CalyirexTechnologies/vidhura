"""Generating today's tasks and completing them."""

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record

from .models import Checklist, Task, TaskItem


def due_on(checklist: Checklist, day) -> bool:
    if checklist.recurrence == Checklist.Recurrence.DAILY:
        return True
    if checklist.recurrence == Checklist.Recurrence.WEEKLY:
        return day.weekday() in (checklist.weekdays or [0])
    if checklist.recurrence == Checklist.Recurrence.MONTHLY:
        return day.day == (checklist.day_of_month or 1)
    return False


def _aware(day, t):
    if t is None:
        return None
    return timezone.make_aware(datetime.combine(day, t))


def _copy_items(task: Task, checklist: Checklist) -> None:
    TaskItem.objects.bulk_create([
        TaskItem(tenant_id=task.tenant_id, task=task, position=i.position, text=i.text, reading_label=i.reading_label,
                 help_text=i.help_text, reading_min=i.reading_min, reading_max=i.reading_max,
                 photo_required=i.photo_required, critical=i.critical)
        for i in checklist.items.all()
    ])


def ensure_day(day, location_ids) -> None:
    """Create the day's checklist tasks for these locations. Safe to call on every page load."""
    if not location_ids:
        return
    existing = set(Task.objects.filter(kind=Task.Kind.CHECKLIST, run_date=day)
                   .values_list("checklist_id", "location_id"))
    checklists = Checklist.objects.filter(is_active=True).exclude(recurrence=Checklist.Recurrence.ON_DEMAND) \
        .prefetch_related("items")
    for checklist in checklists:
        if not due_on(checklist, day):
            continue
        targets = [checklist.location_id] if checklist.location_id else location_ids
        for location_id in targets:
            if location_id not in location_ids or (checklist.id, location_id) in existing:
                continue
            try:
                with transaction.atomic():  # two screens opening at once must not double-create
                    task = Task.objects.create(
                        kind=Task.Kind.CHECKLIST, title=checklist.name, location_id=location_id, checklist=checklist,
                        run_date=day, due_at=_aware(day, checklist.due_time), assignee_role=checklist.assignee_role,
                        assignee_member=checklist.assignee_member, grace_minutes=checklist.grace_minutes,
                        needs_signoff=checklist.needs_signoff, proof_by=_aware(day, checklist.proof_by))
                    _copy_items(task, checklist)
            except IntegrityError:
                pass


def _role_works_here(role, location_id) -> bool:
    """True when at least one active person with this role works at this location."""
    from tenancy.models import Membership

    return Membership.objects.filter(role=role, status=Membership.Status.ACTIVE).filter(
        Q(all_locations=True) | Q(location_links__location_id=location_id)
    ).exists()


def create_cleanup_task(resource, by_member) -> Task:
    """A cleanup task for one resource after a customer (M26).

    Goes to the checklist's role (Helper / Housekeeping) only when someone with that role works at this
    location; otherwise it is left unassigned so everyone on the floor sees it.
    """
    checklist = (Checklist.objects.filter(kind=Checklist.Kind.CLEANUP, resource_kind=resource.kind, is_active=True)
                 .prefetch_related("items").first())
    role = checklist.assignee_role if checklist else None
    if role is not None and not _role_works_here(role, resource.location_id):
        role = None
    now = timezone.now()
    task = Task.objects.create(
        kind=Task.Kind.CLEANUP, title=f"{checklist.name if checklist else 'Clean'}: {resource.name}",
        location_id=resource.location_id, checklist=checklist, resource=resource, run_date=timezone.localdate(),
        due_at=now + timedelta(minutes=resource.cleanup_minutes), priority="high",
        assignee_role=role, created_by=by_member)
    if checklist:
        _copy_items(task, checklist)
    else:
        TaskItem.objects.create(task=task, position=0, text="Clean and reset")
    return task


def visible_tasks(queryset, membership, perms):
    """Managers see every task; everyone else sees theirs, their role's, and unassigned ones."""
    if "tasks.items.view" in perms:
        return queryset
    return queryset.filter(
        Q(assignee_member=membership) | Q(assignee_role=membership.role)
        | Q(assignee_member__isnull=True, assignee_role__isnull=True)
    )


def save_progress(task: Task, membership, items: list[dict], note: str = "", complete: bool = False) -> Task:
    if task.status != Task.Status.OPEN:
        raise ValidationError({"detail": "This task is already finished."})
    now = timezone.now()
    by_id = {str(i.id): i for i in task.items.all()}
    if any(str(e.get("id")) not in by_id for e in items):
        raise ValidationError({"items": "Unknown checklist item."})
    # A step that needs proof can't be ticked until its photo is in (checked before anything is saved).
    no_photo = [by_id[str(e["id"])].text for e in items
                if e.get("done") and by_id[str(e["id"])].photo_required and not by_id[str(e["id"])].photo]
    if no_photo:
        raise ValidationError({"detail": f"Take the photo first: {no_photo[0]}.", "missing": no_photo})
    for entry in items:
        item = by_id[str(entry.get("id"))]
        was_problem = item.problem
        item.done = bool(entry.get("done"))
        item.reading = str(entry.get("reading", item.reading) or "")[:60]
        item.done_at = (item.done_at or now) if item.done else None
        item.problem = bool(entry.get("problem", item.problem))
        item.problem_note = str(entry.get("problem_note", item.problem_note) or "")[:200]
        outside = out_of_range(item)
        if outside:
            item.problem, item.problem_note = True, item.problem_note or outside
        item.save(update_fields=["done", "reading", "done_at", "problem", "problem_note", "updated_at"])
        if item.problem and not was_problem:
            record("checklist.problem", entity=task, summary=f"{task.title}: {item.text}: {item.problem_note or 'problem'}"
                   + (" (critical)" if item.critical else ""))
    if note:
        task.note = note
    if complete:
        missing = [i.text for i in by_id.values() if not i.done or (i.reading_label and not i.reading.strip())
                   or (i.photo_required and not i.photo)]
        if missing:
            raise ValidationError({"detail": "Finish every item and reading first.", "missing": missing})
        task.status = Task.Status.DONE
        task.done_by = membership
        task.done_at = now
        task.late = bool(task.due_at and now > task.due_at + timedelta(minutes=task.grace_minutes))
    task.save()
    if complete:
        record("task.completed", entity=task, summary=f"Done: {task.title}",
               after={"readings": {i.text: i.reading for i in by_id.values() if i.reading_label}})
    return task


def _number(text: str):
    import re

    m = re.search(r"-?\d+(?:\.\d+)?", text or "")
    return Decimal(m.group()) if m else None


def out_of_range(item) -> str:
    """'7 is outside the safe range 1–4' when a reading breaks its limits, else ''."""
    if not item.reading_label or (item.reading_min is None and item.reading_max is None):
        return ""
    value = _number(item.reading)
    if value is None:
        return ""
    lo, hi = item.reading_min, item.reading_max
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        def fmt(v):
            return f"{v.normalize():f}" if v is not None else ""
        span = f"{fmt(lo)}–{fmt(hi)}" if lo is not None and hi is not None else (f"at least {fmt(lo)}" if lo is not None
                                                                              else f"at most {fmt(hi)}")
        return f"{fmt(value)} is outside the safe range {span}"
    return ""


def sign_off(task: Task, membership) -> Task:
    if task.status != Task.Status.DONE:
        raise ValidationError({"detail": "It isn't finished yet."})
    if task.signed_off_at:
        return task
    task.signed_off_by, task.signed_off_at = membership, timezone.now()
    task.save(update_fields=["signed_off_by", "signed_off_at", "updated_at"])
    record("task.signed_off", entity=task, summary=f"Signed off: {task.title}")
    return task


def score(days: int = 7, location_ids=None, today=None) -> dict:
    """How well the checklists were kept: on time, late, missed, and problems found, per list and per person."""
    today = today or timezone.localdate()
    since = today - timedelta(days=days - 1)
    qs = Task.objects.filter(kind=Task.Kind.CHECKLIST, run_date__gte=since, run_date__lte=today)
    if location_ids is not None:
        qs = qs.filter(location_id__in=location_ids)
    now = timezone.now()
    lists, people = {}, {}
    total = on_time = 0
    for t in qs.select_related("done_by__user").prefetch_related("items"):
        due_gone = t.due_at and now > t.due_at + timedelta(minutes=t.grace_minutes)
        if t.status == Task.Status.OPEN and not due_gone:
            continue  # still in time today
        if t.status == Task.Status.OPEN and t.due_at and t.created_at > t.due_at:
            continue  # the list was added after its time had passed: not a miss
        row = lists.setdefault(t.title, {"checklist": t.title, "runs": 0, "on_time": 0, "late": 0, "missed": 0,
                                         "problems": 0})
        row["runs"] += 1
        total += 1
        row["problems"] += sum(1 for i in t.items.all() if i.problem)
        if t.status == Task.Status.DONE:
            if t.late:
                row["late"] += 1
            else:
                row["on_time"] += 1
                on_time += 1
            who = t.done_by.user.name if t.done_by_id and t.done_by.user else "Someone"
            p = people.setdefault(who, {"person": who, "done": 0, "late": 0})
            p["done"] += 1
            p["late"] += 1 if t.late else 0
        else:
            row["missed"] += 1
    for row in lists.values():
        row["score"] = round(row["on_time"] * 100 / row["runs"]) if row["runs"] else None
    return {"days": days, "score": round(on_time * 100 / total) if total else None, "runs": total,
            "checklists": sorted(lists.values(), key=lambda r: (r["score"] if r["score"] is not None else 101)),
            "people": sorted(people.values(), key=lambda p: -p["done"]),
            "problems_today": [{"checklist": i.task.title, "item": i.text, "note": i.problem_note, "critical": i.critical,
                                "task_id": str(i.task_id), "item_id": str(i.id), "location": str(i.task.location_id)}
                               for i in TaskItem.objects.filter(task__run_date=today, problem=True).select_related("task")
                               if location_ids is None or i.task.location_id in location_ids]}


# ---- proof photos ----------------------------------------------------------------------------------------------------
# A step with photo_required needs a photo as proof. Workers add it on the list's own day (business local time) and
# before the list's "proof photos by" time (default: due time + grace). Owners and managers may add it later; those
# photos are marked "added later".


class ProofClosed(Exception):
    """A worker tried to add a proof photo after its deadline (the reason is plain words for them)."""


def proof_deadline(task: Task):
    """When proof photos stop being taken for this task, or None when there is no deadline (one-off tasks, cleanups).

    The list's own "photos by" time, else its due time + grace; never past the end of the task's day.
    """
    if task.kind != Task.Kind.CHECKLIST:
        return None
    end = _aware(task.run_date, time(23, 59))
    if task.proof_by:
        cutoff = task.proof_by
    elif task.due_at:
        cutoff = task.due_at + timedelta(minutes=task.grace_minutes)
    else:
        cutoff = end
    return min(cutoff, end)


def _day_label(day) -> str:
    return f"{day.day} {day:%b}"


def proof_refusal(task: Task, now=None) -> str:
    """Why a worker can't add a proof photo to this task now, or '' when they can."""
    deadline = proof_deadline(task)
    if deadline is None:
        return ""
    now = now or timezone.now()
    today = timezone.localdate(now)
    by = timezone.localtime(deadline).strftime("%H:%M")
    if task.run_date > today:
        return f"Not yet: {task.title} is for {_day_label(task.run_date)}. Add its photos on that day."
    if task.run_date < today:
        return (f"Too late: proof photos for {task.title} were due by {by} on {_day_label(task.run_date)}. "
                "Ask your manager to add them.")
    if now > deadline:
        return f"Too late: proof photos for {task.title} were due by {by} today. Ask your manager to add them."
    return ""


def _name(membership) -> str:
    return membership.user.name if membership and membership.user_id and membership.user else "Someone"


def add_photo(task: Task, item: TaskItem, upload, membership, *, can_add_late: bool) -> TaskItem:
    """Save a photo for one step. Proof photos after the deadline: refused for workers (ProofClosed, and the refusal
    is in the audit log), allowed for owners and managers and marked as added later."""
    now = timezone.now()
    late = False
    if item.photo_required:
        refusal = proof_refusal(task, now)
        if refusal and not can_add_late:
            record("task.photo_refused", entity=task, summary=f"Photo refused, too late: {task.title}: {item.text}",
                   reason=refusal)
            raise ProofClosed(refusal)
        late = bool(refusal)
    item.photo.save(f"{item.id}-{upload.name}"[-80:], upload, save=False)
    item.photo_by, item.photo_at, item.photo_late = membership, now, late
    item.save(update_fields=["photo", "photo_by", "photo_at", "photo_late", "updated_at"])
    record("task.photo_added", entity=task,
           summary=f"Photo for {task.title}: {item.text}" + (f" (added later by {_name(membership)})" if late else ""),
           after={"item": str(item.id), "late": late})
    return item


def photo_state(task: Task, item: TaskItem, now=None) -> str:
    """on_time, late (after the list's due time + grace, but before the photo deadline), added_later (by a manager
    after the deadline), missing (deadline gone, no photo) or waiting (no photo yet, still time)."""
    if item.photo:
        if item.photo_late:
            return "added_later"
        due = task.due_at + timedelta(minutes=task.grace_minutes) if task.due_at else None
        if task.kind == Task.Kind.CHECKLIST and due and item.photo_at and item.photo_at > due:
            return "late"
        return "on_time"
    now = now or timezone.now()
    deadline = proof_deadline(task)
    if deadline is None:
        return "waiting" if task.status == Task.Status.OPEN and task.run_date >= timezone.localdate(now) else "missing"
    return "missing" if now > deadline else "waiting"


def proof_day(tasks, now=None) -> dict:
    """Every proof photo on these tasks (and every one still missing), grouped by task, with counts per state."""
    from core.files import signed_url

    now = now or timezone.now()
    totals = dict.fromkeys(("on_time", "late", "added_later", "missing", "waiting"), 0)
    out = []
    for t in tasks:
        items = [i for i in t.items.all() if i.photo_required or i.photo]
        if not items:
            continue
        rows = []
        for i in items:
            state = photo_state(t, i, now)
            totals[state] += 1
            rows.append({"id": i.id, "text": i.text, "photo_required": i.photo_required, "photo_url": signed_url(i.photo),
                         "photo_by_name": _name(i.photo_by) if i.photo_by_id else "", "photo_at": i.photo_at,
                         "state": state, "problem": i.problem, "problem_note": i.problem_note})
        out.append({"id": t.id, "title": t.title, "kind": t.kind, "location": t.location_id,
                    "location_name": t.location.name, "run_date": t.run_date, "due_at": t.due_at,
                    "proof_by": proof_deadline(t), "status": t.status,
                    "done_by_name": _name(t.done_by) if t.done_by_id else "", "done_at": t.done_at, "items": rows})
    return {"totals": totals, "tasks": out}


def missing_proof(day, location_ids=None, now=None) -> list[tuple[Task, int]]:
    """Today's lists whose photo deadline has gone with proof photos still missing: (task, how many missing).

    Lists added after their deadline had already passed are left out, as the weekly score leaves them out.
    """
    now = now or timezone.now()
    qs = Task.objects.filter(kind=Task.Kind.CHECKLIST, run_date=day, items__photo_required=True, items__photo="") \
        .distinct().select_related("location").prefetch_related("items")
    if location_ids is not None:
        qs = qs.filter(location_id__in=location_ids)
    out = []
    for t in qs:
        deadline = proof_deadline(t)
        if deadline is None or now <= deadline or t.created_at > deadline:
            continue
        n = sum(1 for i in t.items.all() if i.photo_required and not i.photo)
        if n:
            out.append((t, n))
    return sorted(out, key=lambda x: proof_deadline(x[0]))
