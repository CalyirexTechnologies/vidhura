"""People: clocking in with geofence and selfie, the attendance board, the rota and leave."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from core.context import tenant_context

pytestmark = pytest.mark.django_db
SELFIE = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP"


@pytest.fixture
def team(make_user, make_business, add_member):
    owner, cashier, manager = make_user("Owner"), make_user("Cashier"), make_user("Manager")
    tenant = make_business(owner, "salon", "Glow")
    cashier_m = add_member(tenant, cashier, "front_desk")
    manager_m = add_member(tenant, manager, "location_manager")
    with tenant_context(tenant.id):
        from tenancy.models import Location

        location = Location.objects.get()
        location.latitude, location.longitude = Decimal("12.971600"), Decimal("77.594600")  # MG Road, Bengaluru
        location.save()
    return {"tenant": tenant, "owner": owner, "cashier": cashier, "manager": manager, "cashier_m": cashier_m,
            "manager_m": manager_m, "location": location}


def clock(client, team, kind="in", **extra):
    return client.post("/api/people/clock/", {"location": str(team["location"].id), "kind": kind, **extra},
                       format="json")


def test_phone_clock_in_needs_the_geofence_and_a_selfie(team, api):
    me = api(team["cashier"], team["tenant"])
    far = clock(me, team, latitude="12.990000", longitude="77.594600")  # about 2 km away
    assert far.status_code == 400 and far.json()["code"] == "outside_geofence"
    near = {"latitude": "12.971650", "longitude": "77.594650"}
    assert clock(me, team, **near).json()["code"] == "selfie_required"
    ok = clock(me, team, selfie=SELFIE, **near)
    assert ok.status_code == 201 and ok.json()["distance_m"] < 100
    assert clock(me, team, selfie=SELFIE, **near).status_code == 400  # already in
    status = me.get("/api/people/clock/").json()
    assert status["clocked_in"] is True and len(status["today"]) == 1
    assert clock(me, team, "out", **near).status_code == 201
    assert me.get("/api/people/clock/").json()["clocked_in"] is False


def test_counter_clock_in_with_pin_needs_no_location(team):
    from people import services

    with tenant_context(team["tenant"].id):
        event = services.clock(team["cashier_m"], team["location"], "in", source="counter")
        assert event.source == "counter" and event.distance_m is None


def test_board_shows_late_and_not_in(team, api):
    now = timezone.localtime()
    if now.hour < 3 or now.hour > 21:
        pytest.skip("needs a shift window inside today")
    owner, me = api(team["owner"], team["tenant"]), api(team["cashier"], team["tenant"])
    start = (now - timedelta(hours=2)).time().replace(second=0, microsecond=0)
    end = (now + timedelta(hours=1)).time().replace(second=0, microsecond=0)
    for m in ("cashier_m", "manager_m"):
        r = owner.post("/api/people/shifts/", {"membership": str(team[m].id), "location": str(team["location"].id),
                                               "day": now.date().isoformat(), "start": start.isoformat(),
                                               "end": end.isoformat()}, format="json")
        assert r.status_code == 201, r.json()
    clock(me, team, selfie=SELFIE, latitude="12.971600", longitude="77.594600")
    board = {row["name"]: row for row in owner.get("/api/people/board/").json()}
    assert board["Cashier"]["status"] == "late" and board["Cashier"]["late_minutes"] >= 100
    assert board["Manager"]["status"] == "not_in"
    assert me.get("/api/people/board/").status_code == 403  # front desk can't see everyone's attendance
    assert len(me.get("/api/people/shifts/").json()) == 2  # but can see the rota


def test_leave_request_approval_and_balance(team, api):
    me, manager = api(team["cashier"], team["tenant"]), api(team["manager"], team["tenant"])
    types = me.get("/api/people/leave-types/balances/").json()
    casual = next(t for t in types if t["name"] == "Casual leave")
    assert casual["left"] == 12
    today = timezone.localdate()
    req = me.post("/api/people/leave/", {"leave_type": casual["leave_type"], "start_date": today.isoformat(),
                                         "end_date": (today + timedelta(days=1)).isoformat(), "reason": "Family"},
                  format="json").json()
    assert req["status"] == "requested" and req["days"] == 2
    assert me.post(f"/api/people/leave/{req['id']}/approve/").status_code == 403
    assert manager.post(f"/api/people/leave/{req['id']}/approve/").json()["status"] == "approved"
    assert next(t for t in me.get("/api/people/leave-types/balances/").json()
                if t["name"] == "Casual leave")["left"] == 10
    board = {row["name"]: row["status"] for row in manager.get("/api/people/board/").json()}
    assert board["Cashier"] == "on_leave"
    overlap = me.post("/api/people/leave/", {"leave_type": casual["leave_type"], "start_date": today.isoformat(),
                                             "end_date": today.isoformat()}, format="json")
    assert overlap.status_code == 400


def test_a_shift_in_another_week_can_be_edited_and_deleted(team, api):
    owner = api(team["owner"], team["tenant"])
    later = (timezone.localdate() + timedelta(days=21)).isoformat()
    shift = owner.post("/api/people/shifts/", {"membership": str(team["cashier_m"].id), "location": str(team["location"].id),
                                               "day": later, "start": "09:00", "end": "17:00"}, format="json").json()
    assert owner.patch(f"/api/people/shifts/{shift['id']}/", {"end": "18:00"}, format="json").status_code == 200
    assert owner.delete(f"/api/people/shifts/{shift['id']}/").status_code == 204
