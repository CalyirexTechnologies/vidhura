"""Spec §5: OTP sign-in with cookies, CSRF header, refresh, and PIN sessions on counter devices."""

import pytest
from rest_framework.test import APIClient

from accounts.models import OtpChallenge

pytestmark = pytest.mark.django_db


def browser() -> APIClient:
    c = APIClient()
    c.defaults["HTTP_X_APP_CSRF"] = "1"
    return c


def test_otp_sign_in_sets_cookies_and_counts_wrong_attempts(settings):
    settings.DEBUG = True  # the code is only ever echoed in development (see accounts.otp.may_echo)
    c = browser()
    sent = c.post("/api/auth/otp/request/", {"phone": "98765 43210"}, format="json").json()
    assert sent["sent"] and len(sent["dev_code"]) == 6
    wrong = "000000" if sent["dev_code"] != "000000" else "111111"
    assert c.post("/api/auth/otp/verify/", {"phone": "+919876543210", "code": wrong}, format="json").status_code == 400
    assert OtpChallenge.objects.get(phone="+919876543210").attempts == 1  # committed despite the 400
    ok = c.post("/api/auth/otp/verify/", {"phone": "+919876543210", "code": sent["dev_code"]}, format="json")
    assert ok.status_code == 200 and ok.json()["is_new"] is True
    assert "eq_access" in ok.cookies and "eq_refresh" in ok.cookies
    assert ok.cookies["eq_access"]["httponly"]
    assert c.get("/api/me/").json()["user"]["phone"] == "+919876543210"
    assert c.post("/api/auth/refresh/").status_code == 200


def test_state_changing_calls_need_the_csrf_header():
    c = APIClient()
    assert c.post("/api/auth/otp/request/", {"phone": "9876543210"}, format="json").status_code == 403


def test_otp_is_metered_as_a_platform_cost():
    from metering.models import CostEvent

    browser().post("/api/auth/otp/request/", {"phone": "9876543211"}, format="json")
    event = CostEvent.objects.get(feature="auth.otp")  # platform event: no tenant active, so visible here
    assert event.tenant_id is None and event.simulated and event.provider == "dev-echo"


def test_pin_session_on_a_counter_device(make_user, make_business, add_member, api):
    owner = make_user("Owner")
    tenant = make_business(owner, "cafe", "Morning Mist")
    cashier = make_user("Deepa")
    m = add_member(tenant, cashier, "cashier")
    boss = api(owner, tenant)
    location_id = boss.get("/api/locations/").json()[0]["id"]
    reg = boss.post("/api/devices/", {"name": "Counter 1", "kind": "counter", "location": location_id}, format="json")
    token = reg.json()["token"]
    assert boss.post(f"/api/members/{m.id}/pin/", {"pin": "1234"}, format="json").status_code == 204

    till = browser()
    roster = till.post("/api/auth/pin/roster/", {"device_token": token}, format="json").json()
    assert [p["name"] for p in roster["members"]] == ["Deepa"]
    bad = till.post("/api/auth/pin/login/", {"device_token": token, "member_id": str(m.id), "pin": "9999"}, format="json")
    assert bad.status_code == 400
    good = till.post("/api/auth/pin/login/", {"device_token": token, "member_id": str(m.id), "pin": "1234"}, format="json")
    assert good.status_code == 200
    # The PIN session works on front-line screens, but not on back-office ones.
    session = till.get("/api/session/")
    assert session.status_code == 200 and session.json()["scope"] == "pin"
    assert till.get("/api/locations/", HTTP_X_TENANT_ID=str(tenant.id)).status_code == 403


def test_pin_lockout_after_repeated_failures(make_user, make_business, add_member, api):
    owner = make_user("Owner")
    tenant = make_business(owner, "cafe")
    m = add_member(tenant, make_user("Ravi"), "cashier")
    boss = api(owner, tenant)
    loc = boss.get("/api/locations/").json()[0]["id"]
    token = boss.post("/api/devices/", {"name": "C", "kind": "counter", "location": loc}, format="json").json()["token"]
    boss.post(f"/api/members/{m.id}/pin/", {"pin": "4321"}, format="json")
    till = browser()
    for _ in range(5):
        till.post("/api/auth/pin/login/", {"device_token": token, "member_id": str(m.id), "pin": "0000"}, format="json")
    locked = till.post("/api/auth/pin/login/", {"device_token": token, "member_id": str(m.id), "pin": "4321"}, format="json")
    assert locked.status_code == 429
