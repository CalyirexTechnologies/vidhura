"""Table visits from Frigate's person events: the v0 rules from the one-table trial, ported as they were.

Staff and guests are told apart by how long they stay in the table's zone, nothing else (Frigate tracks anonymous
objects; nobody is identified):

  guest       a person seen in the table zone for at least guest_min_s (60 s)
  party       guests whose stays overlap or are less than join_gap_s (30 s) apart; it starts when the first sits and
              ends when the last leaves; its size is the most guests present at once
  approach    a shorter stay in the zone (approach_min_s to guest_min_s, 3-60 s) that starts while a party is seated,
              at least settle_s (5 s) after the party started; the first one is "time to first approach"
  turnaround  the gap between one party leaving and the next one sitting

Frigate can split one seated person into two events when its tracker loses them; the join_gap_s merge absorbs that.
A family member sitting down briefly reads as an approach. Both are limits of v0.

Pure functions on Frigate's event dicts ({id, start_time, end_time, zones}, times in epoch seconds); no database.
"""

from __future__ import annotations

from dataclasses import dataclass

GUEST_MIN_S = 60
APPROACH_MIN_S = 3
JOIN_GAP_S = 30
SETTLE_S = 5
ZONE = "table"


@dataclass(frozen=True)
class Rules:
    guest_min_s: float = GUEST_MIN_S
    approach_min_s: float = APPROACH_MIN_S
    join_gap_s: float = JOIN_GAP_S
    settle_s: float = SETTLE_S
    zone: str = ZONE


def stays(events, now: float, zone: str = ZONE) -> list[tuple[float, float, str]]:
    """(start, end, event id) of every person event that entered the zone; a running event ends at `now`."""
    s = []
    for e in events:
        if zone in (e.get("zones") or []):
            s.append((float(e["start_time"]), float(e["end_time"] or now), str(e.get("id") or "")))
    return sorted(s)


def analyse(events, now: float, rules: Rules = Rules()) -> list[dict]:
    """The parties at one table, oldest first. Each: start, end, size, seated_s, approaches, first_approach_s,
    still_seated, turnaround_s, guest_ids, approach_ids."""
    st = stays(events, now, rules.zone)
    guests = [x for x in st if x[1] - x[0] >= rules.guest_min_s]
    short = [x for x in st if rules.approach_min_s <= x[1] - x[0] < rules.guest_min_s]
    parties: list[dict] = []
    for g in guests:
        if parties and g[0] <= parties[-1]["end"] + rules.join_gap_s:
            p = parties[-1]
            p["end"] = max(p["end"], g[1])
            p["guests"].append(g)
        else:
            parties.append({"start": g[0], "end": g[1], "guests": [g]})
    for p in parties:
        edges = sorted([(a, 1) for a, _, _ in p["guests"]] + [(b, -1) for _, b, _ in p["guests"]])
        n = size = 0
        for _, d in edges:
            n += d
            size = max(size, n)
        p["size"] = size
        p["seated_s"] = p["end"] - p["start"]
        app = [a for a in short if p["start"] + rules.settle_s <= a[0] < p["end"]]
        p["approaches"] = len(app)
        p["first_approach_s"] = (app[0][0] - p["start"]) if app else None
        p["still_seated"] = any(b >= now - 1 for _, b, _ in p["guests"])
        p["guest_ids"] = [i for _, _, i in p["guests"] if i]
        p["approach_ids"] = [i for _, _, i in app if i]
    for i, p in enumerate(parties):
        p["turnaround_s"] = (p["start"] - parties[i - 1]["end"]) if i else None
    return parties
