"""Frigate person events → table visits → service timings next to the bills on the same table.

    poll(camera)            fetch new and still-running events from Frigate, store them, recompute the recent visits
    ingest(camera, ...)     store events (idempotent: one row per Frigate event id)
    recompute(camera, ...)  run the v0 rules (vision/rules.py) over the stored events and bring TableVisit in line:
                            a visit keeps its row as it grows, merges absorb duplicates, nothing is ever doubled
    pos_timings(visits)     sat → order, order → food, bill → left from the table's orders (never invented)
    summary(...)            today's averages; trial cameras left out unless asked for
    occupancy(...)          each mapped table now: occupied for N min with P people, or free for N min

Read-only towards the till: a visit never changes a table's status or a bill.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import frigate
from .models import FrigateCamera, FrigateEvent, FrigateZone, TableVisit
from .rules import analyse

log = logging.getLogger("vision")

DEFAULT_ZONE = "table"
DEFAULT_HOURS = 12
REFETCH_MARGIN_S = 120  # re-read a little before the newest event, in case Frigate listed one late
ONLINE_S = 180  # a camera polled OK within this many seconds is "online"
ORDER_GRACE = timedelta(minutes=15)  # an order made just after the party stood up (paying at the counter) is theirs
TRIAL_CHOICES = ["exclude", "include", "only"]


def _dt(epoch: float | None) -> datetime | None:
    return None if epoch is None else datetime.fromtimestamp(float(epoch), tz=UTC)


def _epoch(dt: datetime | None) -> float | None:
    return None if dt is None else dt.timestamp()


# ---- who sees what -------------------------------------------------------------------------------------------------

def visible(perms, qs=None):
    """The Cameras screen's rule: the owner (manages cameras) sees every camera, managers all but owner-only ones,
    the team only cameras meant for everyone."""
    qs = FrigateCamera.objects.all() if qs is None else qs
    if perms is None or "floor.cameras.manage" in perms:
        return qs
    if "floor.cameras.view" in perms:
        return qs.exclude(audience=FrigateCamera.Audience.OWNER)
    if "floor.cameras.team" in perms:
        return qs.filter(audience=FrigateCamera.Audience.TEAM)
    return qs.none()


def trial_filter(qs, trial: str = "exclude"):
    if trial == "only":
        return qs.filter(is_trial=True)
    return qs if trial == "include" else qs.filter(is_trial=False)


def is_online(cam: FrigateCamera, now: datetime | None = None) -> bool:
    now = now or timezone.now()
    return bool(cam.last_ok_at and (now - cam.last_ok_at).total_seconds() <= ONLINE_S and not cam.last_error)


# ---- events in --------------------------------------------------------------------------------------------------------

def ingest(cam: FrigateCamera, events: list[dict], fetched_after: float | None, now: float) -> int:
    """Store Frigate's events (insert or update by event id). An event we had as still running that Frigate no longer
    lists although the fetch covered its start is closed at the time it was last listed (deleted or lost on restart),
    so a party can never stay "seated" forever. Returns how many rows changed."""
    seen_at = _dt(now)
    changed = 0
    have = {e.event_id: e for e in FrigateEvent.objects.filter(camera=cam, event_id__in=[str(x.get("id")) for x in events])}
    newest = cam.events_cursor
    for raw in events:
        eid = str(raw.get("id") or "")
        if not eid or raw.get("start_time") is None:
            continue
        start, end = _dt(raw["start_time"]), _dt(raw.get("end_time"))
        zones = [str(z) for z in (raw.get("zones") or [])][:20]
        row = have.get(eid)
        if row is None:
            FrigateEvent.objects.create(camera=cam, event_id=eid[:64], label=str(raw.get("label") or "person")[:20],
                                        started_at=start, ended_at=end, zones=zones, seen_at=seen_at)
            changed += 1
        elif (row.started_at, row.ended_at, row.zones) != (start, end, zones):
            row.started_at, row.ended_at, row.zones, row.seen_at = start, end, zones, seen_at
            row.save(update_fields=["started_at", "ended_at", "zones", "seen_at", "updated_at"])
            changed += 1
        else:
            FrigateEvent.objects.filter(pk=row.pk).update(seen_at=seen_at)
        if newest is None or start > newest:
            newest = start
    if fetched_after is not None:
        listed = {str(x.get("id")) for x in events}
        gone = FrigateEvent.objects.filter(camera=cam, ended_at__isnull=True, is_fake=False,
                                           started_at__gte=_dt(fetched_after)).exclude(event_id__in=listed)
        for row in gone:
            row.ended_at = row.seen_at
            row.save(update_fields=["ended_at", "updated_at"])
            changed += 1
    if newest != cam.events_cursor:
        cam.events_cursor = newest
        cam.save(update_fields=["events_cursor", "updated_at"])
    return changed


def fetch_after(cam: FrigateCamera, now: float, hours: float) -> float:
    """Where the next fetch starts: the newest event we have (less a margin), or earlier if an event we hold is still
    running (Frigate filters by start time, and we need its end), never earlier than the window."""
    window = now - hours * 3600
    after = window
    if cam.events_cursor:
        after = max(window, cam.events_cursor.timestamp() - REFETCH_MARGIN_S)
    running = (FrigateEvent.objects.filter(camera=cam, ended_at__isnull=True, is_fake=False,
                                           started_at__gte=_dt(window)).order_by("started_at").first())
    if running:
        after = min(after, running.started_at.timestamp() - 1)
    return after


# ---- visits -----------------------------------------------------------------------------------------------------------

def _zones(cam: FrigateCamera) -> dict[str, str | None]:
    mapping = {z.zone: z.resource_id for z in FrigateZone.objects.filter(camera=cam)}
    return mapping or {DEFAULT_ZONE: None}


def _overlaps(v: TableVisit, start: datetime, end: datetime, now: datetime) -> bool:
    return v.started_at <= end and (v.ended_at or now) >= start


def recompute(cam: FrigateCamera, now: float | None = None, hours: float = DEFAULT_HOURS) -> dict:
    """Bring the camera's visits in the window in line with its stored events. Safe to run any number of times, and
    from two pollers at once (the camera row is locked): a visit keeps its row as it grows, a merge keeps the earliest
    row, and a visit whose events no longer qualify is removed."""
    now = now or time.time()
    now_dt = _dt(now)
    window = now_dt - timedelta(hours=hours)
    counts = {"created": 0, "updated": 0, "deleted": 0}
    with transaction.atomic():
        cam = FrigateCamera.objects.select_for_update().get(pk=cam.pk)
        rows = FrigateEvent.objects.filter(camera=cam).filter(Q(ended_at__isnull=True) | Q(ended_at__gte=window))
        events = [{"id": e.event_id, "start_time": e.started_at.timestamp(), "end_time": _epoch(e.ended_at),
                   "zones": e.zones} for e in rows]
        for zone, resource_id in _zones(cam).items():
            parties = analyse(events, now, cam.rules_for(zone))
            existing = list(TableVisit.objects.filter(camera=cam, zone=zone).filter(
                Q(ended_at__isnull=True) | Q(ended_at__gte=window) | Q(started_at__gte=window)).order_by("started_at"))
            used: set = set()
            for p in parties:
                start, end = _dt(p["start"]), _dt(p["end"])
                ids = set(p["guest_ids"])
                matches = [v for v in existing if v.pk not in used
                           and (ids & set(v.source_event_ids or []) or _overlaps(v, start, end, now_dt))]
                visit = matches[0] if matches else TableVisit(camera=cam, zone=zone)
                for extra in matches[1:]:
                    used.add(extra.pk)
                    extra.delete()
                    counts["deleted"] += 1
                fields = {
                    "resource_id": resource_id, "started_at": start, "ended_at": None if p["still_seated"] else end,
                    "party_size": p["size"], "approaches": p["approaches"],
                    "first_approach_at": None if p["first_approach_s"] is None else start + timedelta(
                        seconds=p["first_approach_s"]),
                    "source_event_ids": sorted(ids), "approach_event_ids": sorted(p["approach_ids"]),
                    "is_trial": cam.is_trial,
                }
                is_new = visit._state.adding
                if is_new or any(getattr(visit, k) != val for k, val in fields.items()):
                    for k, val in fields.items():
                        setattr(visit, k, val)
                    visit.save()
                    counts["created" if is_new else "updated"] += 1
                used.add(visit.pk)
            for v in existing:
                if v.pk not in used and v.started_at >= window:
                    v.delete()
                    counts["deleted"] += 1
            counts["updated"] += _turnarounds(cam, zone, window)
    return counts


def _turnarounds(cam: FrigateCamera, zone: str, window: datetime) -> int:
    """How long the table stood free before each party sat: since the previous party on it left, the same day."""
    changed = 0
    visits = list(TableVisit.objects.filter(camera=cam, zone=zone, started_at__gte=window - timedelta(hours=24))
                  .order_by("started_at"))
    prev = None
    for v in visits:
        gap = None
        if prev and prev.ended_at and prev.ended_at <= v.started_at and (
                timezone.localdate(prev.ended_at) == timezone.localdate(v.started_at)):
            gap = int((v.started_at - prev.ended_at).total_seconds())
        if v.started_at >= window and v.turnaround_s != gap:
            v.turnaround_s = gap
            v.save(update_fields=["turnaround_s", "updated_at"])
            changed += 1
        prev = v
    return changed


# ---- the poller's one step for one camera ---------------------------------------------------------------------------

def poll(cam: FrigateCamera, hours: float = DEFAULT_HOURS, now: float | None = None, server: dict | None = None) -> dict:
    """Fetch, store, recompute. Network first and outside any lock; a Frigate or tunnel outage is recorded on the
    camera (last_error) and the visits are left as they were. Run inside the camera's tenant context."""
    now = now or time.time()
    after = fetch_after(cam, now, hours)
    status = {"last_poll_at": _dt(now)}
    try:
        raw = frigate.events(cam.frigate_camera, after, now)
        if server:
            status.update({k: server[k] for k in ("frigate_version",) if server.get(k)})
            fps = ((server.get("stats") or {}).get("cameras") or {}).get(cam.frigate_camera) or {}
            if fps:
                status["camera_fps"] = fps.get("camera_fps")
        problem = ""
        try:
            if server and "config" in server:  # read once per round for every camera
                conf = server["config"].get(cam.frigate_camera) or {"zones": [], "detect_enabled": None,
                                                                    "exists": False}
            else:
                conf = frigate.camera_config(cam.frigate_camera)
            status["detect_enabled"] = conf["detect_enabled"]
            status["known_zones"] = conf["zones"]
            if not conf["exists"]:
                problem = f"The CCTV analytics device has no camera named {cam.frigate_camera}"
        except frigate.FrigateUnavailable:
            pass  # zones and detect state are nice to have; the events are what matter
    except frigate.FrigateUnavailable as exc:
        FrigateCamera.objects.filter(pk=cam.pk).update(last_poll_at=_dt(now), last_error=str(exc)[:300],
                                                       updated_at=timezone.now())
        return {"ok": False, "error": str(exc)}
    changed = ingest(cam, raw, after, now)
    counts = recompute(cam, now, hours)
    status.update(last_ok_at=_dt(now), last_error=problem)
    FrigateCamera.objects.filter(pk=cam.pk).update(**status, updated_at=timezone.now())
    return {"ok": True, "events": len(raw), "changed": changed, **counts}


def server_status() -> dict:
    """Frigate's version and stats once per poll round (shared by every camera)."""
    out = {}
    try:
        out["stats"] = frigate.stats()
        out["frigate_version"] = str((out["stats"].get("service") or {}).get("version") or "")[:40]
        out["config"] = frigate.cameras_config()
    except frigate.FrigateUnavailable as exc:
        out["error"] = str(exc)
    return out


# ---- the till side ----------------------------------------------------------------------------------------------------

def _orders_for(visit: TableVisit, next_start: datetime | None, now: datetime):
    from sales.models import Order

    if not visit.resource_id:
        return []
    upper = (visit.ended_at + ORDER_GRACE) if visit.ended_at else now
    if next_start and next_start < upper:
        upper = next_start
    return list(Order.objects.filter(resource_id=visit.resource_id, created_at__gte=visit.started_at,
                                     created_at__lt=upper).exclude(status=Order.Status.VOID)
                .prefetch_related("tickets").order_by("created_at"))


def _secs(a: datetime | None, b: datetime | None) -> int | None:
    return None if a is None or b is None else int((b - a).total_seconds())


def pos_timings(visits: list[TableVisit], now: datetime | None = None) -> dict:
    """{visit id: timings} from the table's own records. A step that wasn't recorded is None with a note saying why,
    never a guess. Notes: no_table, no_order, no_kot, not_ready, not_paid, still_seated, paid_after_left."""
    now = now or timezone.now()
    out = {}
    by_zone: dict = {}
    for v in visits:
        by_zone.setdefault((v.camera_id, v.zone), []).append(v)
    nexts = {}
    for (cam_id, zone), group in by_zone.items():
        ordered = sorted(group, key=lambda x: x.started_at)
        later = {x.pk: x.started_at for x in TableVisit.objects.filter(
            camera_id=cam_id, zone=zone, started_at__gt=ordered[0].started_at).only("id", "started_at")}
        starts = sorted(later.values())
        for v in ordered:
            nexts[v.pk] = next((s for s in starts if s > v.started_at), None)
    for v in visits:
        t = {"order": None, "sat_to_order_s": None, "sat_to_order_note": "", "food_ready_at": None,
             "order_to_food_s": None, "order_to_food_note": "", "bill_at": None, "bill_to_left_s": None,
             "bill_to_left_note": ""}
        if not v.resource_id:
            t.update(sat_to_order_note="no_table", order_to_food_note="no_table", bill_to_left_note="no_table")
            out[v.pk] = t
            continue
        orders = _orders_for(v, nexts.get(v.pk), now)
        if not orders:
            t.update(sat_to_order_note="no_order", order_to_food_note="no_order", bill_to_left_note="no_order")
            out[v.pk] = t
            continue
        first = orders[0]
        t["order"] = {"id": str(first.id), "bill_number": first.bill_number, "status": first.status,
                      "created_at": first.created_at, "paid_at": first.paid_at, "total_paise": first.total_paise,
                      "orders": len(orders)}
        t["sat_to_order_s"] = max(0, _secs(v.started_at, first.created_at))
        tickets = list(first.tickets.all())
        ready = [x.ready_at or x.served_at for x in tickets if x.status != "cancelled" and (x.ready_at or x.served_at)]
        if not tickets:
            t["order_to_food_note"] = "no_kot"
        elif not ready:
            t["order_to_food_note"] = "not_ready"
        else:
            t["food_ready_at"] = min(ready)
            t["order_to_food_s"] = max(0, _secs(first.created_at, t["food_ready_at"]))
        paid = [o.paid_at for o in orders if o.paid_at]
        if not paid:
            t["bill_to_left_note"] = "not_paid"
        else:
            # No print or "bill asked" time is recorded on a bill, so the bill's moment is when it was paid.
            t["bill_at"] = max(paid)
            if v.ended_at is None:
                t["bill_to_left_note"] = "still_seated"
            else:
                gap = _secs(t["bill_at"], v.ended_at)
                t["bill_to_left_s"] = gap
                if gap < 0:
                    t["bill_to_left_note"] = "paid_after_left"
        out[v.pk] = t
    return out


# ---- reads for the screens and the voice ------------------------------------------------------------------------------

def day_bounds(day) -> tuple[datetime, datetime]:
    start = timezone.make_aware(datetime.combine(day, datetime.min.time()))
    return start, start + timedelta(days=1)


def _avg(values: list) -> int | None:
    values = [x for x in values if x is not None]
    return int(round(sum(values) / len(values))) if values else None


def _mins(seconds: int | None) -> str:
    if seconds is None:
        return "not recorded"
    m, s = divmod(int(seconds), 60)
    return f"{m} min {s:02d} s" if m < 60 else f"{m // 60} h {m % 60} min"


def summary(visits_qs, day, trial: str, now: datetime | None = None) -> dict:
    """Averages over the day's visits (trial cameras per `trial`): sat → order, order → food, bill → left, turnover,
    seated time, first approach, party size; how many visits each average is over; and one sentence for the voice."""
    now = now or timezone.now()
    start, end = day_bounds(day)
    day_qs = visits_qs.filter(started_at__gte=start, started_at__lt=end)
    visits = list(trial_filter(day_qs, trial).select_related("resource", "camera"))
    left_out = day_qs.filter(is_trial=True).count() if trial == "exclude" else 0
    timings = pos_timings(visits, now)
    col = {k: [] for k in ("sat_to_order_s", "order_to_food_s", "bill_to_left_s", "turnaround_s", "seated_s",
                           "first_approach_s", "party_size")}
    for v in visits:
        t = timings[v.pk]
        col["sat_to_order_s"].append(t["sat_to_order_s"])
        col["order_to_food_s"].append(t["order_to_food_s"])
        col["bill_to_left_s"].append(t["bill_to_left_s"] if (t["bill_to_left_s"] or 0) >= 0 else None)
        col["turnaround_s"].append(v.turnaround_s)
        col["seated_s"].append(_secs(v.started_at, v.ended_at) if v.ended_at else None)
        col["first_approach_s"].append(_secs(v.started_at, v.first_approach_at))
        col["party_size"].append(v.party_size)
    out = {"date": day.isoformat(), "trial": trial, "visits": len(visits),
           "seated_now": sum(1 for v in visits if v.ended_at is None),
           "tables": len({v.resource_id or (v.camera_id, v.zone) for v in visits}),
           "trial_visits_left_out": left_out}
    for k, values in col.items():
        out[f"avg_{k}"] = _avg(values)
        out[f"n_{k}"] = sum(1 for x in values if x is not None)
    out["avg_party_size"] = round(sum(col["party_size"]) / len(visits), 1) if visits else None
    if not visits:
        words = "No table visits from the camera today"
        if left_out:
            words += f" (the trial camera saw {left_out}; ask with trial=include to see them)"
        out["said"] = words + "."
    else:
        label = "trial camera" if visits and all(v.is_trial for v in visits) else "camera"
        out["said"] = (f"Today the {label} saw {len(visits)} table visit{'s' if len(visits) != 1 else ''}"
                       f" ({out['seated_now']} seated now), average party {out['avg_party_size']}. "
                       f"Sat to order {_mins(out['avg_sat_to_order_s'])}, order to food "
                       f"{_mins(out['avg_order_to_food_s'])}, bill to leaving {_mins(out['avg_bill_to_left_s'])}, "
                       f"table free between parties {_mins(out['avg_turnaround_s'])}, first staff approach "
                       f"{_mins(out['avg_first_approach_s'])}.")
    return out


def occupancy(cameras_qs, now: datetime | None = None) -> list[dict]:
    """Each mapped table now, as the camera sees it: occupied (since when, how many) or free (since the last party
    left), or unknown when the camera hasn't been heard from. Never changes the table's own status."""
    now = now or timezone.now()
    rows = []
    zones = FrigateZone.objects.filter(camera__in=cameras_qs, resource__isnull=False).select_related(
        "camera", "resource")
    for z in zones:
        cam = z.camera
        current = (TableVisit.objects.filter(camera=cam, zone=z.zone).order_by("-started_at").first())
        online = is_online(cam, now)
        state, since, people = "unknown", None, 0
        if current and current.ended_at is None:
            state, since, people = "occupied", current.started_at, current.party_size
        elif online and cam.detect_enabled is not False:  # not detecting people: "free" would be a guess
            state = "free"
            since = current.ended_at if current and timezone.localdate(current.ended_at) == timezone.localdate(now) else None
        seconds = int((now - since).total_seconds()) if since else None
        rows.append({"resource": str(z.resource_id), "resource_name": z.resource.name, "location": str(cam.location_id),
                     "camera": str(cam.id), "camera_name": cam.name, "zone": z.zone, "is_trial": cam.is_trial,
                     "online": online, "detect_enabled": cam.detect_enabled, "occupancy": state, "since": since,
                     "seconds": seconds, "people": people,
                     "visit": str(current.id) if current and state == "occupied" else None})
    return rows
