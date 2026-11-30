"""Clocking in and out, the daily attendance board, and leave. Times are the location's local time."""

import math
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record
from tenancy.models import Membership

from .models import ClockEvent, LeaveRequest, LeaveType, PeopleSettings, Shift

STARTER_LEAVE = [("Casual leave", 12, True), ("Sick leave", 6, True), ("Unpaid leave", 0, False)]
MAX_SELFIE_CHARS = 120_000  # ~90 KB JPEG as a data URL


def people_settings() -> PeopleSettings:
    return PeopleSettings.objects.first() or PeopleSettings.objects.create()


def install_starter() -> None:
    if not LeaveType.objects.exists():
        for name, days, paid in STARTER_LEAVE:
            LeaveType.objects.create(name=name, days_per_year=days, paid=paid)
    people_settings()


def distance_m(lat1, lng1, lat2, lng2) -> int:
    """Great-circle distance in metres (haversine)."""
    r = 6_371_000
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp, dl = p2 - p1, math.radians(float(lng2) - float(lng1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(2 * r * math.asin(math.sqrt(a)))


def last_event(membership, day: date | None = None) -> ClockEvent | None:
    day = day or timezone.localdate()
    start = timezone.make_aware(datetime.combine(day, datetime.min.time()))
    return ClockEvent.objects.filter(membership=membership, at__gte=start, at__lt=start + timedelta(days=1)).last()


def clock(membership, location, kind: str, *, source: str, latitude=None, longitude=None, selfie: str = "",
          note: str = "") -> ClockEvent:
    previous = last_event(membership)
    if kind == ClockEvent.Kind.IN and previous and previous.kind == ClockEvent.Kind.IN:
        raise ValidationError({"detail": "You're already clocked in."})
    if kind == ClockEvent.Kind.OUT and (previous is None or previous.kind == ClockEvent.Kind.OUT):
        raise ValidationError({"detail": "You haven't clocked in yet."})
    distance = None
    if source == ClockEvent.Source.PHONE:
        if latitude is None or longitude is None:
            raise ValidationError({"detail": "Turn on location to clock in from your phone."})
        if location.latitude is None or location.longitude is None:
            raise ValidationError({"detail": "This location has no map position yet. Ask a manager to set it."})
        distance = distance_m(latitude, longitude, location.latitude, location.longitude)
        if distance > location.clock_radius_m:
            raise ValidationError({"detail": f"You're {distance} m away. Clock in at {location.name}.",
                                   "code": "outside_geofence"})
        if kind == ClockEvent.Kind.IN and people_settings().selfie_required and not selfie:
            raise ValidationError({"detail": "Take a selfie to clock in.", "code": "selfie_required"})
    if selfie and (not selfie.startswith("data:image/") or len(selfie) > MAX_SELFIE_CHARS):
        raise ValidationError({"selfie": "The photo is too large or not an image."})
    event = ClockEvent.objects.create(membership=membership, location=location, kind=kind, at=timezone.now(),
                                      source=source, latitude=latitude, longitude=longitude, distance_m=distance,
                                      selfie=selfie, note=note)
    who = membership.user.name if membership.user_id else "Someone"
    record(f"attendance.clock_{kind}", entity=event, summary=f"{who} clocked {kind} at {location.name} ({source})")
    return event


def _local(dt) -> datetime:
    return timezone.localtime(dt)


def day_board(day: date, location_ids=None) -> list[dict]:
    """Everyone expected or present on a day: in, out, late, not in yet, on leave."""
    settings = people_settings()
    now = timezone.localtime()
    start = timezone.make_aware(datetime.combine(day, datetime.min.time()))
    shifts = Shift.objects.filter(day=day).select_related("membership__user", "membership__role", "location")
    events = ClockEvent.objects.filter(at__gte=start, at__lt=start + timedelta(days=1)).select_related(
        "membership__user", "membership__role", "location")
    leave = LeaveRequest.objects.filter(status=LeaveRequest.Status.APPROVED, start_date__lte=day, end_date__gte=day)
    if location_ids is not None:
        shifts, events = shifts.filter(location_id__in=location_ids), events.filter(location_id__in=location_ids)
    people: dict = {}

    def person(m):
        return people.setdefault(m.id, {
            "member_id": str(m.id), "name": (m.user.name if m.user_id else "") or m.title or "—",
            "role": m.role.name, "shift": None, "location": None, "first_in": None, "last_out": None,
            "clocked_in": False, "minutes_worked": 0, "status": "off", "late_minutes": 0, "selfie": False,
        })

    for s in shifts:
        p = person(s.membership)
        p["shift"] = {"start": s.start.strftime("%H:%M"), "end": s.end.strftime("%H:%M")}
        p["location"] = s.location.name
    open_since = {}
    for e in events:
        p = person(e.membership)
        p["location"] = p["location"] or e.location.name
        if e.kind == ClockEvent.Kind.IN:
            p["first_in"] = p["first_in"] or _local(e.at).strftime("%H:%M")
            p["selfie"] = p["selfie"] or bool(e.selfie)
            open_since[e.membership_id] = e.at
            p["clocked_in"] = True
        else:
            p["last_out"] = _local(e.at).strftime("%H:%M")
            if since := open_since.pop(e.membership_id, None):
                p["minutes_worked"] += int((e.at - since).total_seconds() // 60)
            p["clocked_in"] = False
    for mid, since in open_since.items():
        people[mid]["minutes_worked"] += int((timezone.now() - since).total_seconds() // 60)
    on_leave = {lr.membership_id for lr in leave}
    for m in Membership.objects.filter(id__in=on_leave).select_related("user", "role"):
        person(m)

    for mid, p in people.items():
        if mid in on_leave and not p["first_in"]:
            p["status"] = "on_leave"
            continue
        shift = p["shift"]
        if shift:
            shift_start = timezone.make_aware(datetime.combine(day, datetime.strptime(shift["start"], "%H:%M").time()))
            if p["first_in"]:
                first = timezone.make_aware(datetime.combine(day, datetime.strptime(p["first_in"], "%H:%M").time()))
                late = int((first - shift_start).total_seconds() // 60)
                p["late_minutes"] = late if late > settings.grace_minutes else 0
            elif day == now.date() and now > shift_start + timedelta(minutes=settings.not_in_after_minutes):
                p["status"] = "not_in"
                continue
            elif day < now.date():
                p["status"] = "absent"
                continue
        if p["clocked_in"]:
            p["status"] = "late" if p["late_minutes"] else "in"
        elif p["first_in"]:
            p["status"] = "out"
        elif shift:
            p["status"] = "due"
    order = {"not_in": 0, "late": 1, "in": 2, "due": 3, "out": 4, "on_leave": 5, "absent": 6, "off": 7}
    return sorted(people.values(), key=lambda p: (order[p["status"]], p["name"]))


def month_summary(membership, year: int, month: int) -> dict:
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    days_present, late_days, minutes = 0, 0, 0
    d = first
    while d < nxt and d <= timezone.localdate():
        row = next((p for p in day_board(d) if p["member_id"] == str(membership.id)), None)
        if row and row["first_in"]:
            days_present += 1
            late_days += bool(row["late_minutes"])
            minutes += row["minutes_worked"]
        d += timedelta(days=1)
    leave_days = leave_days_in(LeaveRequest.objects.filter(
        membership=membership, status=LeaveRequest.Status.APPROVED, start_date__lt=nxt, end_date__gte=first),
        first, nxt)
    return {"year": year, "month": month, "days_present": days_present, "late_days": late_days,
            "hours_worked": round(minutes / 60, 1), "leave_days": leave_days}


def leave_balance(membership, leave_type: LeaveType, year: int) -> float:
    used = sum(lr.days for lr in LeaveRequest.objects.filter(
        membership=membership, leave_type=leave_type, status=LeaveRequest.Status.APPROVED,
        start_date__year=year))
    return float(Decimal(leave_type.days_per_year)) - used


def request_leave(membership, leave_type: LeaveType, start: date, end: date, half_day: bool, reason: str):
    if end < start:
        raise ValidationError({"end_date": "The end date is before the start."})
    if half_day and end != start:
        raise ValidationError({"half_day": "A half day is a single day."})
    clash = LeaveRequest.objects.filter(membership=membership, status__in=[LeaveRequest.Status.REQUESTED,
                                                                           LeaveRequest.Status.APPROVED]).filter(
        Q(start_date__lte=end) & Q(end_date__gte=start))
    if clash.exists():
        raise ValidationError({"detail": "You already have leave on those days."})
    req = LeaveRequest.objects.create(membership=membership, leave_type=leave_type, start_date=start, end_date=end,
                                      half_day=half_day, reason=reason)
    record("leave.requested", entity=req, summary=f"Leave asked: {leave_type.name}, {start} to {end}")
    return req


def decide_leave(req: LeaveRequest, approve: bool, by, perms) -> LeaveRequest:
    if "people.leave.approve" not in perms:
        raise PermissionDenied("Only a manager can decide leave.")
    if req.membership_id == by.id:
        raise PermissionDenied("Someone else has to approve your own leave.")
    if req.status != LeaveRequest.Status.REQUESTED:
        raise ValidationError({"detail": "This leave is already decided."})
    req.status = LeaveRequest.Status.APPROVED if approve else LeaveRequest.Status.REJECTED
    req.decided_by, req.decided_at = by, timezone.now()
    req.save()
    record(f"leave.{req.status}", entity=req, summary=f"Leave {req.status}: {req.leave_type.name}, "
                                                      f"{req.start_date} to {req.end_date}")
    return req

def leave_days_in(requests, first, nxt) -> float:
    """Days of these leave requests that fall in [first, nxt): a leave across two months splits between them."""
    from datetime import timedelta as _td

    total = 0.0
    for lr in requests:
        if lr.half_day:
            total += 0.5 if first <= lr.start_date < nxt else 0
            continue
        start, end = max(lr.start_date, first), min(lr.end_date, nxt - _td(days=1))
        if end >= start:
            total += (end - start).days + 1
    return total
