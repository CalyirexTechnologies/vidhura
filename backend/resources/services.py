"""The cleaning cycle (spec M26): Ready → In use → Needs cleaning → Cleaning → Ready.

The next customer cannot use a resource that still needs cleaning; only a manager override can,
and the override is written to the audit log.
"""

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record
from tasks.models import Task
from tasks.services import create_cleanup_task

from .models import Resource, ResourceEvent

R = Resource.Status
NORMAL = {
    (R.READY, R.IN_USE),
    (R.READY, R.NEEDS_CLEANING),  # e.g. a spill: anyone may flag it
    (R.IN_USE, R.NEEDS_CLEANING),
    (R.NEEDS_CLEANING, R.CLEANING),
    (R.NEEDS_CLEANING, R.READY),
    (R.CLEANING, R.READY),
}


def transition(resource: Resource, to: str, membership, perms, *, override: bool = False) -> Resource:
    if to not in R.values:
        raise ValidationError({"to": "Unknown status."})
    current = resource.status
    if current == to:
        return resource
    is_override = (current, to) not in NORMAL
    if is_override:
        if not override:
            raise ValidationError({"detail": "This still needs cleaning before the next customer.", "code": "needs_cleaning"})
        if "resources.turnover.override" not in perms:
            raise PermissionDenied("Only a manager can skip the cleaning step.")
    _set_status(resource, to, membership, is_override)
    if current == R.IN_USE:  # the party left: tables pushed together for them go with it
        for other in Resource.objects.filter(joined_to=resource):
            other.joined_to = None
            other.save(update_fields=["joined_to", "updated_at"])
            if other.status == R.IN_USE:
                _set_status(other, to, membership, is_override)
    return resource


def _set_status(resource: Resource, to: str, membership, is_override: bool) -> None:
    current = resource.status
    resource.status = to
    resource.status_since = timezone.now()
    fields = ["status", "status_since", "updated_at"]
    if current == R.IN_USE:
        resource.guests, resource.seated_at, resource.waiter = 0, None, None
        fields += ["guests", "seated_at", "waiter"]
    elif to == R.IN_USE and resource.seated_at is None:
        resource.seated_at = resource.status_since
        fields.append("seated_at")
    resource.save(update_fields=fields)
    ResourceEvent.objects.create(resource=resource, from_status=current, to_status=to, by_member=membership,
                                 override=is_override)

    if to == R.NEEDS_CLEANING:
        create_cleanup_task(resource, membership)
    if to == R.READY:
        _close_cleanup_tasks(resource, membership, skipped=is_override and current == R.IN_USE)
    if to == R.IN_USE and is_override:
        _close_cleanup_tasks(resource, membership, skipped=True)  # seated before cleaning: record it as skipped
    if is_override:
        record("resource.override", entity=resource, summary=f"{resource.name}: cleaning skipped ({current} → {to})",
               before={"status": current}, after={"status": to})


def _close_cleanup_tasks(resource: Resource, membership, *, skipped: bool) -> None:
    now = timezone.now()
    for task in Task.objects.filter(resource=resource, kind=Task.Kind.CLEANUP, status=Task.Status.OPEN):
        task.items.update(done=not skipped, done_at=None if skipped else now, updated_at=now)
        task.status = Task.Status.SKIPPED if skipped else Task.Status.DONE
        task.done_by = membership
        task.done_at = now
        task.save(update_fields=["status", "done_by", "done_at", "updated_at"])


# ---- the party at a table: seat, guests, move, join --------------------------------------------------------------

MAX_GUESTS = 60


def _open_bills(resource: Resource):
    from sales.models import Order

    return Order.objects.filter(resource=resource, status=Order.Status.OPEN)


def seat(resource: Resource, guests: int, membership, perms, *, waiter=None, override: bool = False) -> Resource:
    """Seat a party: the table goes in use with how many people and who is serving them."""
    if resource.joined_to_id:
        raise ValidationError({"detail": f"{resource.name} is joined to {resource.joined_to.name}. Seat them there."})
    if resource.status == R.IN_USE:
        raise ValidationError({"detail": f"{resource.name} already has guests."})
    if not 1 <= guests <= MAX_GUESTS:
        raise ValidationError({"guests": "How many people? At least 1."})
    transition(resource, R.IN_USE, membership, perms, override=override)
    resource.guests, resource.waiter = guests, waiter or membership
    resource.save(update_fields=["guests", "waiter", "updated_at"])
    _open_bills(resource).filter(covers__isnull=True).update(covers=guests)
    record("resource.seated", entity=resource, summary=f"{resource.name}: {guests} seated")
    return resource


def set_guests(resource: Resource, guests: int) -> Resource:
    if resource.status != R.IN_USE or resource.joined_to_id:
        raise ValidationError({"detail": f"No one is seated at {resource.name}."})
    if not 1 <= guests <= MAX_GUESTS:
        raise ValidationError({"guests": "How many people? At least 1."})
    resource.guests = guests
    resource.save(update_fields=["guests", "updated_at"])
    _open_bills(resource).update(covers=guests)
    return resource


def _check_free(resource: Resource, other: Resource) -> None:
    if other.id == resource.id or other.location_id != resource.location_id:
        raise ValidationError({"to": "Pick another table here."})
    if other.status != R.READY or other.joined_to_id or _open_bills(other).exists():
        raise ValidationError({"to": f"{other.name} isn't free."})


def move(resource: Resource, to: Resource, membership, perms) -> Resource:
    """The party moves to another free table, with their open bill; the old table goes for cleaning."""
    if resource.status != R.IN_USE or resource.joined_to_id:
        raise ValidationError({"detail": f"No one is seated at {resource.name}."})
    _check_free(resource, to)
    guests, waiter, since = resource.guests, resource.waiter, resource.seated_at
    _open_bills(resource).update(resource=to)
    transition(to, R.IN_USE, membership, perms)
    to.guests, to.waiter, to.seated_at = guests, waiter, since
    to.save(update_fields=["guests", "waiter", "seated_at", "updated_at"])
    transition(resource, R.NEEDS_CLEANING, membership, perms)
    record("resource.moved", entity=to, summary=f"Party of {guests} moved from {resource.name} to {to.name}")
    return to


def join(resource: Resource, other: Resource, membership, perms) -> Resource:
    """Push a free table together with a seated one for a bigger group; one bill, both tables in use."""
    if resource.status != R.IN_USE or resource.joined_to_id:
        raise ValidationError({"detail": f"Seat the group at {resource.name} first."})
    _check_free(resource, other)
    transition(other, R.IN_USE, membership, perms)
    other.joined_to = resource
    other.save(update_fields=["joined_to", "updated_at"])
    record("resource.joined", entity=resource, summary=f"{other.name} joined to {resource.name}")
    return resource


def unjoin(other: Resource, membership, perms) -> Resource:
    main = other.joined_to
    if main is None:
        raise ValidationError({"detail": f"{other.name} isn't joined to another table."})
    other.joined_to = None
    other.save(update_fields=["joined_to", "updated_at"])
    transition(other, R.NEEDS_CLEANING, membership, perms)
    return main


def claim_for_bill(resource: Resource, covers: int | None) -> Resource:
    """A bill was started for a free table: the party is sitting there now."""
    if resource.status == R.READY and not resource.joined_to_id:
        _set_status(resource, R.IN_USE, None, False)
        if covers:
            resource.guests = covers
            resource.save(update_fields=["guests", "updated_at"])
    elif resource.status == R.IN_USE and covers and covers != resource.guests and not resource.joined_to_id:
        resource.guests = covers
        resource.save(update_fields=["guests", "updated_at"])
    return resource


def seats(guests: int, tables: list) -> dict:
    """Which seats are taken: the party fills the main table first, then the tables joined to it."""
    out, left = {}, guests
    for t in tables:
        taken = min(left, t.capacity)
        left -= taken
        out[t.id] = [{"n": n, "taken": n <= taken} for n in range(1, max(t.capacity, 1) + 1)]
    if left > 0 and tables:  # more people than chairs: extra chairs pulled up at the main table
        first = tables[0].id
        out[first] += [{"n": len(out[first]) + i, "taken": True, "extra": True} for i in range(1, left + 1)]
    return out


def board(resources, floors) -> dict:
    """The floor board: every floor, its tables, the seats at each and who is sitting there, with the open bill."""
    from django.db.models import Count, Sum

    from sales.models import Order

    now = timezone.now()
    resources = list(resources.select_related("waiter__user", "joined_to"))
    bills = {r["resource_id"]: r for r in Order.objects.filter(
        resource_id__in=[r.id for r in resources], status=Order.Status.OPEN).values("resource_id").annotate(
        total=Sum("total_paise"), n=Count("id"))}
    first_bill = {o.resource_id: o for o in Order.objects.filter(
        resource_id__in=[r.id for r in resources], status=Order.Status.OPEN).order_by("created_at")}
    joined = {}
    for r in resources:
        if r.joined_to_id:
            joined.setdefault(r.joined_to_id, []).append(r)
    seat_map = {}
    for r in resources:
        if not r.joined_to_id:
            seat_map.update(seats(r.guests if r.status == R.IN_USE else 0, [r, *joined.get(r.id, [])]))

    def row(r):
        b = bills.get(r.id)
        waiting = r.status in (R.NEEDS_CLEANING, R.CLEANING)
        since = int((now - r.status_since).total_seconds())
        o = first_bill.get(r.id)
        return {"id": str(r.id), "name": r.name, "kind": r.kind, "capacity": r.capacity, "status": r.status,
                "seconds_in_status": since, "cleaning_overdue": waiting and since > r.cleanup_minutes * 60,
                "guests": r.guests if r.status == R.IN_USE else 0,
                "seated_minutes": int((now - r.seated_at).total_seconds() // 60) if r.seated_at and r.status == R.IN_USE else None,
                "waiter_name": ((r.waiter.user.name if r.waiter.user_id else "") or r.waiter.title) if r.waiter else "",
                "joined_to": str(r.joined_to_id) if r.joined_to_id else None,
                "joined_to_name": r.joined_to.name if r.joined_to_id else "",
                "joined": [j.name for j in joined.get(r.id, [])],
                "bill": {"order": str(o.id), "total_paise": b["total"] or 0, "bills": b["n"]} if b and o else None,
                "seats": seat_map.get(r.id, [])}

    out = []
    by_floor = {}
    for r in resources:
        by_floor.setdefault(r.floor_id, []).append(r)
    groups = [(f, by_floor.pop(f.id, [])) for f in floors]
    if by_floor.get(None):
        groups.append((None, by_floor.pop(None)))
    for f, rows in groups:
        tables = [row(r) for r in rows]
        out.append({"id": str(f.id) if f else None, "name": f.name if f else "", "location": str(f.location_id) if f else None,
                    "tables": tables, "seats": sum(t["capacity"] for t in tables),
                    "guests": sum(t["guests"] for t in tables), "free": sum(1 for t in tables if t["status"] == R.READY),
                    "in_use": sum(1 for t in tables if t["status"] == R.IN_USE),
                    "open_bills_paise": sum((t["bill"] or {}).get("total_paise", 0) for t in tables)})
    return {"floors": out, "guests": sum(f["guests"] for f in out), "seats": sum(f["seats"] for f in out),
            "free": sum(f["free"] for f in out), "in_use": sum(f["in_use"] for f in out)}
