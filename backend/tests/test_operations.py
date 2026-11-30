"""To-do lists (M27), cleaning between customers (M26), counter staff, invites and message delivery."""

import pytest
from django.utils import timezone

from audit.models import AuditLog
from core.context import tenant_context
from resources.models import Resource
from tasks.models import Checklist, Task

pytestmark = pytest.mark.django_db


@pytest.fixture
def cafe(make_user, make_business, add_member):
    owner = make_user("Owner")
    tenant = make_business(owner, "cafe", "Morning Mist")
    cashier = make_user("Cashier")
    helper = make_user("Helper")
    add_member(tenant, cashier, "cashier")
    add_member(tenant, helper, "helper")
    return {"tenant": tenant, "owner": owner, "cashier": cashier, "helper": helper}


def test_new_cafe_gets_checklists_tables_and_helper_role(cafe):
    with tenant_context(cafe["tenant"].id):
        assert set(Checklist.objects.values_list("kind", flat=True)) >= {"opening", "during", "closing", "cleanup"}
        assert Resource.objects.filter(kind="table").count() == 6
        cleanup = Checklist.objects.get(kind="cleanup", resource_kind="table")
        assert cleanup.assignee_role.key == "helper"


def test_todo_list_is_generated_once_per_day_and_readings_are_required(cafe, api):
    client = api(cafe["owner"], cafe["tenant"])
    first = client.get("/api/tasks/").json()
    again = client.get("/api/tasks/").json()
    assert len(first) == len(again) >= 3  # opening, during service, closing (+ weekly on Mondays)
    opening = next(t for t in first if t["title"] == "Opening")
    fridge = next(i for i in opening["items"] if i["reading_label"] == "Fridge °C")

    all_done = [{"id": i["id"], "done": True} for i in opening["items"]]
    resp = client.post(f"/api/tasks/{opening['id']}/progress/", {"items": all_done, "complete": True}, format="json")
    assert resp.status_code == 400  # readings missing

    with_readings = [{"id": i["id"], "done": True, "reading": "4" if i["reading_label"] else ""} for i in opening["items"]]
    resp = client.post(f"/api/tasks/{opening['id']}/progress/", {"items": with_readings, "complete": True}, format="json")
    assert resp.status_code == 200 and resp.json()["status"] == "done"
    assert next(i for i in resp.json()["items"] if i["id"] == fridge["id"])["reading"] == "4"
    with tenant_context(cafe["tenant"].id):
        assert AuditLog.objects.filter(action="task.completed").exists()


def test_cleaning_between_customers_blocks_the_next_customer(cafe, api):
    cashier, helper, owner = (api(cafe[k], cafe["tenant"]) for k in ("cashier", "helper", "owner"))
    table = cashier.get("/api/resources/").json()[0]
    url = f"/api/resources/{table['id']}/transition/"

    assert cashier.post(url, {"to": "in_use"}, format="json").json()["status"] == "in_use"
    assert cashier.post(url, {"to": "needs_cleaning"}, format="json").json()["status"] == "needs_cleaning"

    # The helper sees the cleanup task straight away.
    cleanup = [t for t in helper.get("/api/tasks/").json() if t["kind"] == "cleanup"]
    assert len(cleanup) == 1 and cleanup[0]["resource"] == table["id"]

    # The next customer cannot sit there yet; the cashier cannot override; a manager can (and it is audited).
    blocked = cashier.post(url, {"to": "in_use"}, format="json")
    assert blocked.status_code == 400 and blocked.json()["code"] == "needs_cleaning"
    assert cashier.post(url, {"to": "in_use", "override": True}, format="json").status_code == 403
    assert owner.post(url, {"to": "in_use", "override": True}, format="json").status_code == 200
    with tenant_context(cafe["tenant"].id):
        assert AuditLog.objects.filter(action="resource.override").count() == 1
        assert Task.objects.get(kind="cleanup").status == "skipped"

    # Normal path: guests leave, the helper completes the cleanup checklist, the table is ready again.
    owner.post(url, {"to": "needs_cleaning"}, format="json")
    task = next(t for t in helper.get("/api/tasks/").json() if t["kind"] == "cleanup" and t["status"] == "open")
    items = [{"id": i["id"], "done": True} for i in task["items"]]
    assert helper.post(f"/api/tasks/{task['id']}/progress/", {"items": items, "complete": True},
                       format="json").status_code == 200
    assert next(r for r in cashier.get("/api/resources/").json() if r["id"] == table["id"])["status"] == "ready"


def test_cleanup_goes_to_everyone_when_no_helper_works_there(make_user, make_business, add_member, api):
    owner = make_user("Owner")
    tenant = make_business(owner, "cafe", "No Helper Café")
    cashier_user = make_user("Cashier")
    add_member(tenant, cashier_user, "cashier")
    cashier = api(cashier_user, tenant)
    table = cashier.get("/api/resources/").json()[0]
    url = f"/api/resources/{table['id']}/transition/"
    cashier.post(url, {"to": "in_use"}, format="json")
    cashier.post(url, {"to": "needs_cleaning"}, format="json")

    cleanup = [t for t in cashier.get("/api/tasks/").json() if t["kind"] == "cleanup"]
    assert len(cleanup) == 1  # no helper on the team, so the cashier sees it
    with tenant_context(tenant.id):
        assert Task.objects.get(kind="cleanup").assignee_role is None


def test_counter_staff_without_a_phone_need_a_pin(cafe, api):
    owner = api(cafe["owner"], cafe["tenant"])
    helper_role = next(r for r in owner.get("/api/roles/").json() if r["key"] == "helper")
    body = {"name": "Raju", "role_id": helper_role["id"], "all_locations": True}
    assert owner.post("/api/members/", body, format="json").status_code == 400
    resp = owner.post("/api/members/", {**body, "pin": "4321"}, format="json")
    assert resp.status_code == 201
    member = resp.json()
    assert member["user"]["pin_only"] is True and member["status"] == "active" and member["has_pin"] is True


def test_invited_people_become_active_when_they_open_the_app(cafe, api, make_user):
    owner = api(cafe["owner"], cafe["tenant"])
    role = next(r for r in owner.get("/api/roles/").json() if r["key"] == "server")
    resp = owner.post("/api/members/", {"name": "Neha", "phone": "9812300001", "role_id": role["id"],
                                        "all_locations": True}, format="json")
    assert resp.status_code == 201 and resp.json()["status"] == "invited"
    from accounts.models import User

    neha = User.objects.get(phone="+919812300001")
    assert api(neha, cafe["tenant"]).get("/api/session/").status_code == 404  # not active yet
    me = api(neha).get("/api/me/").json()  # first open of the app activates the invite
    assert [b["name"] for b in me["businesses"]] == ["Morning Mist"]
    assert api(neha, cafe["tenant"]).get("/api/session/").status_code == 200


def test_counter_session_menu_shows_only_front_line_screens(cafe, api):
    from rest_framework.test import APIClient

    owner = api(cafe["owner"], cafe["tenant"])
    location = owner.get("/api/locations/").json()[0]["id"]
    token = owner.post("/api/devices/", {"name": "Till", "kind": "counter", "location": location},
                       format="json").json()["token"]
    with tenant_context(cafe["tenant"].id):
        from tenancy.models import Membership

        member = Membership.objects.get(user=cafe["cashier"])
    owner.post(f"/api/members/{member.id}/pin/", {"pin": "1234"}, format="json")
    till = APIClient()
    till.defaults["HTTP_X_APP_CSRF"] = "1"
    till.post("/api/auth/pin/login/", {"device_token": token, "member_id": str(member.id), "pin": "1234"}, format="json")
    nav = {i["key"] for g in till.get("/api/session/").json()["nav"] for i in g["items"]}
    assert {"todo", "floor_board", "home"} <= nav
    assert not any(k.startswith("settings.") for k in nav)
    assert till.get("/api/tasks/").status_code == 200  # front-line screens work in a PIN session


def test_gst_scheme_and_fssai_rules(cafe, api):
    owner = api(cafe["owner"], cafe["tenant"])
    base = {"name": "Kiosk", "city": "Bengaluru", "state_code": "29"}
    assert owner.post("/api/locations/", {**base, "gst_scheme": "unregistered", "gstin": "27AAPFU0939F1ZV"},
                      format="json").status_code == 400
    assert owner.post("/api/locations/", {**base, "fssai_number": "1234567890123"}, format="json").status_code == 400
    ok = owner.post("/api/locations/", {**base, "gst_scheme": "unregistered", "fssai_number": "12345678901234"},
                    format="json")
    assert ok.status_code == 201 and ok.json()["gst_scheme"] == "unregistered"


@pytest.fixture
def msg91(settings, monkeypatch):
    settings.MESSAGING = {**settings.MESSAGING, "MODE": "msg91", "MSG91_AUTH_KEY": "test-key",
                          "MSG91_WA_NUMBER": "919000000000", "MSG91_WA_OTP_TEMPLATE": "otp_login",
                          "MSG91_SMS_OTP_TEMPLATE_ID": "sms-otp-tpl", "CHANNELS": ["whatsapp", "sms"]}
    calls = []
    outcomes = {}

    def fake_post(url, payload, headers, timeout=15):
        calls.append((url, payload, headers))
        return outcomes.get("whatsapp" if "whatsapp" in url else "sms", (200, {"type": "success"}))

    monkeypatch.setattr("messaging.providers.post_json", fake_post)
    return calls, outcomes


def test_otp_goes_by_whatsapp_first_and_is_metered(msg91):
    from messaging import service
    from metering.models import CostEvent

    calls, _ = msg91
    assert service.send_otp("+919876543210", "123456") == "whatsapp"
    url, payload, headers = calls[0]
    template = payload["payload"]["template"]
    assert headers["authkey"] == "test-key" and template["name"] == "otp_login"
    assert template["to_and_components"][0]["to"] == ["919876543210"]
    assert template["to_and_components"][0]["components"]["body_1"]["value"] == "123456"
    event = CostEvent.objects.get(feature="auth.otp")
    assert event.provider == "msg91" and event.sku == "whatsapp.authentication" and not event.simulated


def test_otp_falls_back_to_sms_and_never_echoes_in_production(msg91, api):
    calls, outcomes = msg91
    outcomes["whatsapp"] = (400, {"type": "error", "message": "template not approved"})
    resp = api().post("/api/auth/otp/request/", {"phone": "9876543212"}, format="json")
    assert resp.status_code == 200 and "dev_code" not in resp.json()  # real delivery: the code is never returned
    sms = [p for u, p, h in calls if "flow" in u][0]
    assert sms["template_id"] == "sms-otp-tpl" and sms["recipients"][0]["mobiles"] == "919876543212"
    assert len(sms["recipients"][0]["otp"]) == 6

    outcomes["sms"] = (500, {"type": "error"})
    assert api().post("/api/auth/otp/request/", {"phone": "9876543213"}, format="json").status_code == 503


def test_overdue_cleanup_is_flagged(cafe, api):
    cashier = api(cafe["cashier"], cafe["tenant"])
    table = cashier.get("/api/resources/").json()[1]
    cashier.post(f"/api/resources/{table['id']}/transition/", {"to": "in_use"}, format="json")
    cashier.post(f"/api/resources/{table['id']}/transition/", {"to": "needs_cleaning"}, format="json")
    with tenant_context(cafe["tenant"].id):
        Resource.objects.filter(id=table["id"]).update(status_since=timezone.now() - timezone.timedelta(minutes=10))
    flagged = next(r for r in cashier.get("/api/resources/").json() if r["id"] == table["id"])
    assert flagged["cleaning_overdue"] is True


def test_at_most_five_owners(cafe, api):
    owner = api(cafe["owner"], cafe["tenant"])
    owner_role = next(r for r in owner.get("/api/roles/").json() if r["key"] == "owner")
    for n in range(4):  # the founder + 4 more = 5
        resp = owner.post("/api/members/", {"name": f"Partner {n}", "phone": f"98123000{10 + n}",
                                            "role_id": owner_role["id"], "all_locations": True}, format="json")
        assert resp.status_code == 201, resp.json()
    sixth = owner.post("/api/members/", {"name": "Too many", "phone": "9812300099", "role_id": owner_role["id"],
                                         "all_locations": True}, format="json")
    assert sixth.status_code == 400 and "5 owners" in str(sixth.json())


def test_terms_must_be_accepted_before_creating_a_business(api, make_user):
    person = make_user("New")
    body = {"name": "Corner Shop", "template": "cafe", "location": {"name": "Main", "city": "Mysuru", "state_code": "29"}}
    assert api(person).post("/api/businesses/", body, format="json").status_code == 400
    me = api(person).patch("/api/me/", {"accept_terms": True}, format="json").json()
    assert me["user"]["terms_accepted"] is True
    assert api(person).post("/api/businesses/", body, format="json").status_code == 201
