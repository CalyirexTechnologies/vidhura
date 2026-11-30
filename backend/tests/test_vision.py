"""CCTV table visits from Frigate person events: the v0 rules, incremental polling, the till join, trial cameras,
the live-frame proxy and tenant isolation. Frigate is never called: every test feeds recorded-style JSON."""

from datetime import timedelta
from io import StringIO

import pytest
from django.utils import timezone

from core.context import tenant_context
from vision import frigate, services
from vision.rules import Rules, analyse

from .test_sales import shop  # noqa: F401

T = 1_000_000.0


def ev(a, b, z=("table", "sitout"), i=None):
    return {"id": i or f"e{a}", "start_time": T + a, "end_time": None if b is None else T + b, "zones": list(z)}


# The v0 selftest's events, exactly (table_timing.py on the Jetson).
V0_EVENTS = [
    ev(0, 600), ev(10, 620),          # two guests, one party, 620 s
    ev(30, 40),                        # waiter 30 s after sitting, 10 s stay
    ev(200, 205),                      # second approach
    ev(2, 4),                          # inside SETTLE_S: not an approach
    ev(100, 101),                      # under APPROACH_MIN_S: ignored
    ev(640, 900),                      # tracker split of a guest 20 s later: same party
    ev(300, 900, ("sitout",)),         # someone in the sit-out, never at the table: ignored
    ev(1500, None),                    # next party, still seated at now
    ev(1600, 1610),
]


@pytest.fixture(autouse=True)
def _no_frigate(monkeypatch):
    """No network in tests: any Frigate call a test didn't fake fails as an outage."""
    def offline(*_a, **_k):
        raise frigate.FrigateUnavailable("Frigate can't be reached (test)")

    monkeypatch.setattr(frigate, "_get", offline)


# ---- the v0 rules, ported as they were ------------------------------------------------------------------------------

def test_v0_selftest_exactly():
    p = analyse(V0_EVENTS, now=T + 2000)
    assert len(p) == 2, p
    a, b = p
    assert (a["size"], a["seated_s"], a["approaches"], a["first_approach_s"]) == (2, 900, 2, 30), a
    assert a["turnaround_s"] is None and not a["still_seated"]
    assert (b["size"], b["turnaround_s"], b["first_approach_s"], b["still_seated"]) == (1, 600, 100, True), b
    assert analyse([], now=T) == []


def test_two_guests_are_one_party_of_two():
    (p,) = analyse([ev(0, 600), ev(10, 620)], now=T + 2000)
    assert (p["size"], p["start"], p["end"]) == (2, T, T + 620)
    assert sorted(p["guest_ids"]) == ["e0", "e10"]


def test_approach_timing_counts_short_stays_while_seated():
    (p,) = analyse([ev(0, 600), ev(30, 40), ev(200, 205)], now=T + 2000)
    assert (p["approaches"], p["first_approach_s"], sorted(p["approach_ids"])) == (2, 30, ["e200", "e30"])


def test_settle_window_ignores_a_short_stay_right_after_sitting():
    (p,) = analyse([ev(0, 600), ev(2, 4), ev(3, 9), ev(5, 11)], now=T + 2000)
    assert p["approaches"] == 1 and p["first_approach_s"] == 5  # (3, 9) starts inside the 5 s; (5, 11) is the first


def test_stays_under_three_seconds_are_ignored():
    (p,) = analyse([ev(0, 600), ev(100, 101), ev(300, 302)], now=T + 2000)
    assert p["approaches"] == 0 and p["first_approach_s"] is None


def test_a_tracker_split_merges_into_the_same_party():
    (p,) = analyse([ev(0, 600), ev(620, 900)], now=T + 2000)  # lost for 20 s, found again
    assert (p["seated_s"], p["size"]) == (900, 1)
    assert len(analyse([ev(0, 600), ev(640, 900)], now=T + 2000)) == 2  # 40 s apart: two parties


def test_sit_out_only_people_are_ignored():
    assert analyse([ev(300, 900, ("sitout",))], now=T + 2000) == []


def test_a_party_still_seated_runs_to_now():
    (p,) = analyse([ev(1500, None)], now=T + 2000)
    assert p["still_seated"] and p["seated_s"] == 500


def test_rules_are_configurable():
    events = [ev(0, 30)]
    assert analyse(events, now=T + 100) == []
    (p,) = analyse(events, now=T + 100, rules=Rules(guest_min_s=20))
    assert p["seated_s"] == 30


# ---- the database side ----------------------------------------------------------------------------------------------

@pytest.fixture
def cam(shop, api):  # noqa: F811
    """The café's Frigate camera, zone 'table' watching Table 3."""
    owner = api(shop["owner"], shop["tenant"])
    res = owner.post("/api/vision/cameras/", {"location": str(shop["location"].id), "name": "Sit-out",
                                              "frigate_camera": "sitout_cam"}, format="json")
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["is_trial"] is True and body["guest_min_s"] == 60
    with tenant_context(shop["tenant"].id):
        from resources.models import Resource

        t3 = Resource.objects.get(location=shop["location"], name="Table 3")
    mapped = owner.put(f"/api/vision/cameras/{body['id']}/zones/", {"zones": [{"zone": "table", "resource": str(t3.id)}]},
                       format="json")
    assert mapped.status_code == 200 and mapped.json()["zones"][0]["resource_name"] == "Table 3"
    return {"id": body["id"], "table": t3, "owner": owner}


def _cam(shop, cam):  # noqa: F811
    from vision.models import FrigateCamera

    return FrigateCamera.objects.get(pk=cam["id"])


def _visits(shop):  # noqa: F811
    from vision.models import TableVisit

    with tenant_context(shop["tenant"].id):
        return list(TableVisit.objects.order_by("started_at"))


def _poll(shop, cam, events, now, monkeypatch, **kw):  # noqa: F811
    monkeypatch.setattr(frigate, "events", lambda camera, after, now=None: [e for e in events if e["start_time"] >= after])
    with tenant_context(shop["tenant"].id):
        return services.poll(_cam(shop, cam), now=now, **kw)


def test_incremental_polling_is_idempotent_and_never_duplicates(shop, cam, monkeypatch):  # noqa: F811
    now = timezone.now().timestamp()
    s = now - 3000  # a party that sat 50 minutes ago
    e1 = {"id": "a", "start_time": s, "end_time": None, "zones": ["sitout", "table"]}
    res = _poll(shop, cam, [e1], s + 30, monkeypatch)
    assert res["ok"] and _visits(shop) == []  # 30 s at the table: not a guest yet
    _poll(shop, cam, [e1], s + 70, monkeypatch)
    (v,) = _visits(shop)
    assert v.ended_at is None and v.party_size == 1 and v.is_trial and v.resource_id == cam["table"].id
    again = _poll(shop, cam, [e1], s + 70, monkeypatch)
    assert (again["created"], again["deleted"], again["changed"]) == (0, 0, 0) and len(_visits(shop)) == 1
    e2 = {"id": "b", "start_time": s + 100, "end_time": None, "zones": ["table"]}
    w = {"id": "w", "start_time": s + 200, "end_time": s + 210, "zones": ["table"]}
    _poll(shop, cam, [e1, e2, w], s + 400, monkeypatch)
    (v2,) = _visits(shop)
    assert v2.pk == v.pk and v2.party_size == 2 and v2.approaches == 1
    assert v2.first_approach_at == services._dt(s + 200)
    # Both leave; a tracker split 20 s later belongs to the same visit; then the table stands free.
    e1 = {**e1, "end_time": s + 900}
    e2 = {**e2, "end_time": s + 950}
    split = {"id": "c", "start_time": s + 970, "end_time": s + 1100, "zones": ["table"]}
    _poll(shop, cam, [e1, e2, w, split], s + 1200, monkeypatch)
    (v3,) = _visits(shop)
    assert v3.pk == v.pk and v3.ended_at == services._dt(s + 1100) and sorted(v3.source_event_ids) == ["a", "b", "c"]
    # The next party, 10 minutes later: a second visit, with the turnover since the first one left.
    nxt = {"id": "d", "start_time": s + 1700, "end_time": None, "zones": ["table"]}
    for _ in range(3):
        _poll(shop, cam, [e1, e2, w, split, nxt], s + 1800, monkeypatch)
    first, second = _visits(shop)
    assert first.pk == v.pk and second.turnaround_s == 600 and second.ended_at is None


def test_an_outage_is_recorded_and_the_visits_stay(shop, cam, monkeypatch):  # noqa: F811
    now = timezone.now().timestamp()
    _poll(shop, cam, [{"id": "a", "start_time": now - 500, "end_time": None, "zones": ["table"]}], now, monkeypatch)
    assert len(_visits(shop)) == 1

    def down(*_a, **_k):
        raise frigate.FrigateUnavailable("Frigate can't be reached (tunnel down)")

    monkeypatch.setattr(frigate, "events", down)
    with tenant_context(shop["tenant"].id):
        res = services.poll(_cam(shop, cam), now=now + 60)
        c = _cam(shop, cam)
    assert not res["ok"] and "tunnel down" in c.last_error and len(_visits(shop)) == 1
    assert not services.is_online(c)


def test_an_event_frigate_no_longer_lists_is_closed(shop, cam, monkeypatch):  # noqa: F811
    now = timezone.now().timestamp()
    e = {"id": "gone", "start_time": now - 500, "end_time": None, "zones": ["table"]}
    _poll(shop, cam, [e], now - 100, monkeypatch)
    _poll(shop, cam, [], now, monkeypatch)  # Frigate restarted and dropped it
    (v,) = _visits(shop)
    assert v.ended_at is not None


def test_run_frigate_command_polls_every_business_once(shop, cam, monkeypatch):  # noqa: F811
    from django.core.management import call_command

    monkeypatch.setattr(frigate, "events", lambda camera, after, now=None: [
        {"id": "x", "start_time": now - 400, "end_time": None, "zones": ["table"]}])  # `now` from the poller
    monkeypatch.setattr(services, "server_status", lambda: {"frigate_version": "0.18.2-test", "stats": {
        "cameras": {"sitout_cam": {"camera_fps": 5.0}}}})
    monkeypatch.setattr(frigate, "camera_config", lambda name: {"zones": ["sitout", "table"], "detect_enabled": True,
                                                               "detect_fps": 5, "exists": True})
    from vision.management.commands import run_frigate

    monkeypatch.setattr(run_frigate.Command, "tenants", staticmethod(lambda only: [(shop["tenant"].id, "Chai Point")]))
    out = StringIO()
    call_command("run_frigate", "--tenant", str(shop["tenant"].id), stdout=out)
    call_command("run_frigate", "--tenant", str(shop["tenant"].id), stdout=out)
    assert "Chai Point / Sit-out: 1 events fetched" in out.getvalue()
    assert len(_visits(shop)) == 1
    with tenant_context(shop["tenant"].id):
        c = _cam(shop, cam)
    assert (c.frigate_version, c.camera_fps, c.detect_enabled, c.known_zones) == ("0.18.2-test", 5.0, True,
                                                                                 ["sitout", "table"])


# ---- the till join ----------------------------------------------------------------------------------------------------

def _visit(shop, cam, sat_min_ago, left_min_ago=None, trial=None, now=None):  # noqa: F811
    from vision.models import TableVisit

    now = now or timezone.now()
    with tenant_context(shop["tenant"].id):
        c = _cam(shop, cam)
        return TableVisit.objects.create(camera=c, zone="table", resource=cam["table"],
                                         started_at=now - timedelta(minutes=sat_min_ago),
                                         ended_at=None if left_min_ago is None else now - timedelta(minutes=left_min_ago),
                                         party_size=2, is_trial=c.is_trial if trial is None else trial)


def _order(shop, resource, created, paid=None, status="open", ready=None, kot=True):  # noqa: F811
    from sales.models import KitchenTicket, Order

    with tenant_context(shop["tenant"].id):
        o = Order.objects.create(location=shop["location"], resource=resource, status=status, mode="dine_in",
                                 total_paise=24000, paid_at=paid)
        Order.objects.filter(pk=o.pk).update(created_at=created)
        if kot:
            KitchenTicket.objects.create(order=o, location=shop["location"], number=1, ready_at=ready,
                                         status="ready" if ready else "new")
        return o


def test_service_timings_line_up_with_the_bill_on_the_mapped_table(shop, cam, api):  # noqa: F811
    now = timezone.now()
    _visit(shop, cam, sat_min_ago=40, left_min_ago=10, now=now)
    _order(shop, cam["table"], now - timedelta(minutes=37), paid=now - timedelta(minutes=15), status="paid",
           ready=now - timedelta(minutes=27))
    with tenant_context(shop["tenant"].id):
        from resources.models import Resource

        other = Resource.objects.get(location=shop["location"], name="Table 4")
    _order(shop, other, now - timedelta(minutes=39))  # another table: not theirs
    _order(shop, cam["table"], now - timedelta(minutes=38), status="void")  # cancelled: not theirs
    (v,) = cam["owner"].get("/api/vision/visits/").json()
    pos = v["pos"]
    assert (pos["sat_to_order_s"], pos["order_to_food_s"], pos["bill_to_left_s"]) == (180, 600, 300)
    assert v["resource_name"] == "Table 3" and v["seated"] is False and v["party_size"] == 2
    summary = cam["owner"].get("/api/vision/timings/?trial=include").json()
    assert (summary["avg_sat_to_order_s"], summary["avg_order_to_food_s"], summary["avg_bill_to_left_s"]) == (180, 600, 300)
    assert summary["visits"] == 1 and summary["avg_party_size"] == 2.0 and "Sat to order 3 min 00 s" in summary["said"]


def test_steps_that_were_not_recorded_say_so(shop, cam):  # noqa: F811
    now = timezone.now()
    nothing = _visit(shop, cam, sat_min_ago=200, left_min_ago=180, now=now)
    no_kot = _visit(shop, cam, sat_min_ago=170, left_min_ago=150, now=now)
    _order(shop, cam["table"], now - timedelta(minutes=165), kot=False)
    not_ready = _visit(shop, cam, sat_min_ago=140, left_min_ago=120, now=now)
    _order(shop, cam["table"], now - timedelta(minutes=135))
    seated = _visit(shop, cam, sat_min_ago=20, now=now)
    _order(shop, cam["table"], now - timedelta(minutes=18), paid=now - timedelta(minutes=2), status="paid",
           ready=now - timedelta(minutes=8))
    with tenant_context(shop["tenant"].id):
        t = services.pos_timings([nothing, no_kot, not_ready, seated])
    assert t[nothing.pk]["sat_to_order_s"] is None and t[nothing.pk]["sat_to_order_note"] == "no_order"
    assert t[no_kot.pk]["order_to_food_note"] == "no_kot" and t[no_kot.pk]["bill_to_left_note"] == "not_paid"
    assert t[not_ready.pk]["order_to_food_s"] is None and t[not_ready.pk]["order_to_food_note"] == "not_ready"
    assert t[seated.pk]["bill_to_left_s"] is None and t[seated.pk]["bill_to_left_note"] == "still_seated"
    assert t[seated.pk]["order_to_food_s"] == 600 and t[seated.pk]["bill_at"] is not None


def test_an_unmapped_zone_has_no_table_to_join(shop, cam):  # noqa: F811
    from vision.models import TableVisit

    with tenant_context(shop["tenant"].id):
        v = TableVisit.objects.create(camera=_cam(shop, cam), zone="sitout", started_at=timezone.now())
        t = services.pos_timings([v])[v.pk]
    assert t["sat_to_order_note"] == "no_table" and t["order"] is None


def test_trial_camera_visits_stay_out_of_the_averages(shop, cam):  # noqa: F811
    _visit(shop, cam, sat_min_ago=30, left_min_ago=5)
    owner = cam["owner"]
    real = owner.get("/api/vision/timings/").json()
    assert real["visits"] == 0 and real["trial_visits_left_out"] == 1 and "trial camera saw 1" in real["said"]
    both = owner.get("/api/vision/timings/?trial=include").json()
    assert both["visits"] == 1 and both["avg_seated_s"] == 25 * 60
    assert owner.get("/api/vision/visits/?trial=exclude").json() == []
    assert len(owner.get("/api/vision/visits/").json()) == 1  # the visit list shows the trial camera by default
    # Turning the trial off makes its visits count.
    assert owner.patch(f"/api/vision/cameras/{cam['id']}/", {"is_trial": False}, format="json").status_code == 200
    assert owner.get("/api/vision/timings/").json()["visits"] == 1


def test_occupancy_is_read_only_and_honest(shop, cam, monkeypatch):  # noqa: F811
    from vision.models import FrigateCamera

    owner = cam["owner"]
    with tenant_context(shop["tenant"].id):
        FrigateCamera.objects.filter(pk=cam["id"]).update(last_ok_at=timezone.now(), detect_enabled=False)
    (row,) = owner.get("/api/vision/occupancy/").json()
    assert row["occupancy"] == "unknown"  # Frigate isn't detecting people: "free" would be a guess
    with tenant_context(shop["tenant"].id):
        FrigateCamera.objects.filter(pk=cam["id"]).update(detect_enabled=True)
    v = _visit(shop, cam, sat_min_ago=12)
    (row,) = owner.get("/api/vision/occupancy/").json()
    assert (row["occupancy"], row["people"], row["resource_name"]) == ("occupied", 2, "Table 3")
    assert 700 <= row["seconds"] <= 740
    with tenant_context(shop["tenant"].id):
        from vision.models import TableVisit

        TableVisit.objects.filter(pk=v.pk).update(ended_at=timezone.now() - timedelta(minutes=3))
        cam["table"].refresh_from_db()
        assert cam["table"].status == "ready"  # the camera never moves the table's own status
    (row,) = owner.get("/api/vision/occupancy/").json()
    assert row["occupancy"] == "free" and 170 <= row["seconds"] <= 200


# ---- the live frame, permissions and isolation -----------------------------------------------------------------------

def test_frame_proxy_checks_permissions_and_hides_frigate(shop, cam, api, settings, monkeypatch):  # noqa: F811
    asked = []

    def fake_get(path, params=None, timeout=None):
        asked.append((path, params))
        return b"\xff\xd8\xff\xe0jpeg", "image/jpeg"

    monkeypatch.setattr(frigate, "_get", fake_get)
    owner = cam["owner"]
    res = owner.get(f"/api/vision/cameras/{cam['id']}/frame.jpg?h=720")
    assert res.status_code == 200 and res["Content-Type"] == "image/jpeg" and res.content.startswith(b"\xff\xd8")
    assert asked == [("/api/sitout_cam/latest.jpg", {"h": 720})]
    assert settings.FRIGATE["URL"] not in str(res.headers) and "no-store" in res["Cache-Control"]
    # The team (cashier) sees only cameras meant for everyone; managers all but owner-only ones.
    cashier = api(shop["cashier"], shop["tenant"])
    assert cashier.get(f"/api/vision/cameras/{cam['id']}/frame.jpg").status_code == 404
    manager = api(shop["manager"], shop["tenant"])
    assert manager.get(f"/api/vision/cameras/{cam['id']}/frame.jpg").status_code == 200
    owner.patch(f"/api/vision/cameras/{cam['id']}/", {"audience": "owner"}, format="json")
    assert manager.get(f"/api/vision/cameras/{cam['id']}/frame.jpg").status_code == 404
    assert manager.get("/api/vision/cameras/").json() == []
    assert cashier.patch(f"/api/vision/cameras/{cam['id']}/", {"is_trial": False}, format="json").status_code == 403
    assert manager.put(f"/api/vision/cameras/{cam['id']}/zones/", {"zones": []}, format="json").status_code == 403
    # Recorder down: a plain 503, not a server error.
    monkeypatch.setattr(frigate, "_get", lambda *a, **k: (_ for _ in ()).throw(frigate.FrigateUnavailable("down")))
    assert owner.get(f"/api/vision/cameras/{cam['id']}/frame.jpg").status_code == 503


def test_another_business_sees_nothing(shop, cam, api, make_user, make_business, monkeypatch):  # noqa: F811
    monkeypatch.setattr(frigate, "_get", lambda *a, **k: (b"\xff\xd8x", "image/jpeg"))
    _visit(shop, cam, sat_min_ago=10)
    stranger = make_user("Other owner")
    other = make_business(stranger, "cafe", "Other Cafe")
    client = api(stranger, other)
    assert client.get("/api/vision/cameras/").json() == []
    assert client.get(f"/api/vision/cameras/{cam['id']}/frame.jpg").status_code == 404
    assert client.get("/api/vision/visits/").json() == []
    assert client.get("/api/vision/occupancy/").json() == []
    assert client.get("/api/vision/timings/?trial=include").json()["visits"] == 0
    # Mapping a zone to another business's table is refused.
    mine = client.post("/api/vision/cameras/", {"location": str(_loc(other).id), "name": "X",
                                               "frigate_camera": "x1"}, format="json").json()
    bad = client.put(f"/api/vision/cameras/{mine['id']}/zones/",
                     {"zones": [{"zone": "table", "resource": str(cam["table"].id)}]}, format="json")
    assert bad.status_code == 400


def _loc(tenant):
    from tenancy.models import Location

    with tenant_context(tenant.id):
        return Location.objects.get()


def test_remapping_a_zone_moves_todays_visits(shop, cam):  # noqa: F811
    v = _visit(shop, cam, sat_min_ago=5)
    with tenant_context(shop["tenant"].id):
        from resources.models import Resource

        t4 = Resource.objects.get(location=shop["location"], name="Table 4")
    res = cam["owner"].put(f"/api/vision/cameras/{cam['id']}/zones/",
                           {"zones": [{"zone": "table", "resource": str(t4.id)}]}, format="json")
    assert res.status_code == 200
    with tenant_context(shop["tenant"].id):
        v.refresh_from_db()
    assert v.resource_id == t4.id
