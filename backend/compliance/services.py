"""Licence renewals on To-do, and what Home says about licences running out.

The rule: while a licence is due for renewal (inside its reminder window, or already expired) there is exactly one
open renewal task for it, due on the expiry date, for the owner or the outlet's managers. A new expiry date (a
renewal) closes it. `sync_all` runs whenever To-do loads and from the scheduler, so nothing is ever missed.
"""

from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from audit.services import record

from . import catalogue
from .models import Licence

SOON_DAYS = 7  # Home warns this many days before the expiry date


def short_date(day) -> str:
    return f"{day.day} {day:%b}"


def long_date(day) -> str:
    return f"{day.day} {day:%b %Y}"


def _outlets() -> int:
    from tenancy.models import Location

    return Location.objects.filter(is_active=True).count()


def _where(licence, outlets: int) -> str:
    return f" ({licence.location.name})" if licence.location_id and outlets > 1 else ""


def _lower_first(label: str) -> str:
    """'Trade licence' -> 'trade licence' after 'Renew'; acronyms (FSSAI, GST) stay as they are."""
    first = label.split(" ", 1)[0]
    return label if first.isupper() or not label else label[0].lower() + label[1:]


def task_title(licence, today, outlets: int) -> str:
    verb = "expired" if licence.expires_on < today else "expires"
    return f"Renew {_lower_first(licence.label)}{_where(licence, outlets)}: {verb} {short_date(licence.expires_on)}"[:160]


def _due_at(licence):
    return timezone.make_aware(datetime.combine(licence.expires_on, time(23, 59)))


def _priority(licence, today) -> str:
    return "high" if licence.days_left(today) <= SOON_DAYS else "normal"


def _task_location_id(licence):
    """A task belongs to an outlet: the licence's own, else the first outlet (whole-business licences)."""
    from tenancy.models import Location

    if licence.location_id:
        return licence.location_id
    first = (Location.objects.filter(is_active=True).order_by("created_at").first()
             or Location.objects.order_by("created_at").first())
    return first.id if first else None


def _assignee_role(location_id):
    """The outlet's managers when one works there, else the owner. Front-line staff never get renewals."""
    from access.models import Role
    from tenancy.models import Membership

    manager = Role.objects.filter(key="location_manager").first()
    if manager and Membership.objects.filter(role=manager, status=Membership.Status.ACTIVE).filter(
            Q(all_locations=True) | Q(location_links__location_id=location_id)).exists():
        return manager
    return Role.objects.filter(key="owner").first()


def _create_task(licence, today, outlets: int):
    from tasks.models import Task, TaskItem

    location_id = _task_location_id(licence)
    if location_id is None:
        return None
    with transaction.atomic():  # two screens loading To-do at once must not make two tasks
        locked = Licence.objects.select_for_update().filter(id=licence.id).first()
        if locked is None or locked.task_id:
            return locked.task if locked else None
        task = Task.objects.create(
            kind=Task.Kind.SYSTEM, title=task_title(licence, today, outlets), location_id=location_id,
            run_date=today, due_at=_due_at(licence), grace_minutes=0, priority=_priority(licence, today),
            assignee_role=_assignee_role(location_id))
        TaskItem.objects.create(task=task, position=0, text="Renew it, then enter the new expiry date",
                                help_text=catalogue.get(licence.kind).hint[:200])
        Licence.objects.filter(id=licence.id).update(task=task)
    licence.task = task
    return task


def _refresh(task, licence, today, outlets: int) -> None:
    """Keep an open renewal task in step with the licence (new dates, expired today, a closer deadline)."""
    wanted = {"title": task_title(licence, today, outlets), "due_at": _due_at(licence),
              "priority": _priority(licence, today), "location_id": _task_location_id(licence) or task.location_id}
    changed = [f for f, v in wanted.items() if getattr(task, f) != v]
    if changed:
        for f in changed:
            setattr(task, f, wanted[f])
        task.save(update_fields=[*changed, "updated_at"])


def close_task(licence, membership=None, *, renewed: bool) -> None:
    """Close the licence's open renewal task: done when it was renewed, skipped when it no longer needs doing."""
    from tasks.models import Task

    task = licence.task if licence.task_id else None
    if task is not None and task.status == Task.Status.OPEN:
        now = timezone.now()
        task.status = Task.Status.DONE if renewed else Task.Status.SKIPPED
        task.done_at = now
        task.done_by = membership if renewed else None
        task.late = bool(renewed and task.due_at and now > task.due_at)
        task.save(update_fields=["status", "done_at", "done_by", "late", "updated_at"])
        if renewed:
            task.items.update(done=True, done_at=now)
            record("task.completed", entity=task, summary=f"Done: {task.title} (new expiry "
                                                         f"{long_date(licence.expires_on)})")
    if licence.task_id is not None:
        licence.task = None
        Licence.objects.filter(id=licence.id).update(task=None)


def sync(licence, today=None, outlets: int | None = None):
    """Make the To-do match this licence: one open renewal task while it is due, none otherwise."""
    from tasks.models import Task

    today = today or timezone.localdate()
    outlets = _outlets() if outlets is None else outlets
    task = licence.task if licence.task_id else None
    is_open = task is not None and task.status == Task.Status.OPEN
    if not licence.in_window(today):
        if task is not None:
            close_task(licence, renewed=False)
        return None
    if task is None:
        return _create_task(licence, today, outlets)
    if is_open:
        _refresh(task, licence, today, outlets)
    return task


def sync_all(today=None) -> int:
    """Every licence of the active business; returns how many renewal tasks were added. Cheap when nothing changed."""
    today = today or timezone.localdate()
    outlets = _outlets()
    added = 0
    for licence in Licence.objects.filter(expires_on__isnull=False).select_related("task", "location"):
        had = licence.task_id
        sync(licence, today, outlets)
        added += 1 if licence.task_id and not had else 0
    return added


def visible(qs, request):
    """Licences of the outlets this person works at, and the whole-business ones."""
    allowed = getattr(request, "allowed_location_ids", None)
    return qs if allowed is None else qs.filter(Q(location_id__in=allowed) | Q(location__isnull=True))


def running_out(location_ids=None, today=None, days: int = SOON_DAYS) -> list[Licence]:
    """Expired licences and those expiring within `days`, soonest (most overdue) first."""
    today = today or timezone.localdate()
    qs = Licence.objects.filter(expires_on__isnull=False, expires_on__lte=today + timedelta(days=days)) \
        .select_related("location").order_by("expires_on")
    if location_ids is not None:
        qs = qs.filter(Q(location_id__in=location_ids) | Q(location__isnull=True))
    return list(qs)


def when_words(days_left: int) -> str:
    """'expired 3 days ago', 'expired yesterday', 'expires today', 'expires tomorrow', 'expires in 5 days'."""
    if days_left < -1:
        return f"expired {-days_left} days ago"
    if days_left == -1:
        return "expired yesterday"
    if days_left == 0:
        return "expires today"
    if days_left == 1:
        return "expires tomorrow"
    return f"expires in {days_left} days"


def feed_items(location_ids=None, today=None) -> list[dict]:
    """Home: one line per licence that has expired or runs out within a week."""
    today = today or timezone.localdate()
    outlets = _outlets()
    out = []
    for licence in running_out(location_ids, today):
        left = licence.days_left(today)
        out.append({
            "kind": "licence_expired" if left < 0 else "licence_expiring",
            "severity": "high" if left < 0 else "medium",
            "title": f"{licence.label}{_where(licence, outlets)} {when_words(left)}",
            "detail": ("Renew it now, then enter the new expiry date." if left < 0
                       else f"Expires on {long_date(licence.expires_on)}. Renew it and enter the new date."),
            "href": f"/app/settings/licences?licence={licence.id}",
        })
    return out


def link_for_task(task) -> str:
    """The licence screen, opened on the licence this renewal task is for; empty for any other task."""
    licence_id = Licence.objects.filter(task_id=task.id).values_list("id", flat=True).first()
    return f"/app/settings/licences?licence={licence_id}" if licence_id else ""
