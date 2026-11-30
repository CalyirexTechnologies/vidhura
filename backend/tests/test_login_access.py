"""Sign-in limited to authorized mobile numbers (settings.LOGIN): every way in is checked by the server."""

import pytest
from rest_framework.test import APIClient

from accounts.models import LoginEvent, OtpChallenge

pytestmark = pytest.mark.django_db

ALLOWED = "+919000000111"
OTHER = "+919000000222"


def browser() -> APIClient:
    c = APIClient()
    c.defaults["HTTP_X_APP_CSRF"] = "1"
    return c


@pytest.fixture
def limited(settings):
    settings.DEBUG = True  # codes are echoed on screen in development
    settings.LOGIN = {"ALLOW_ONLY": {ALLOWED, "+919000000333", "+919000000444", "+919000000555"}}
    return settings


def sign_in(c: APIClient, phone: str):
    sent = c.post("/api/auth/otp/request/", {"phone": phone}, format="json").json()
    return c.post("/api/auth/otp/verify/", {"phone": phone, "code": sent["dev_code"]}, format="json")


def test_the_sign_in_page_learns_how_many_numbers_may_sign_in_but_not_which(limited):
    body = browser().get("/api/auth/access/").json()
    assert body["restricted"] is True and body["numbers"] == 4
    assert "+91 ••••• 00111" in body["masked"] and not any("9000000111" in m for m in body["masked"])


def test_an_authorized_number_signs_in_and_renews_its_session(limited):
    c = browser()
    assert sign_in(c, "90000 00111").status_code == 200
    assert c.get("/api/me/").json()["user"]["phone"] == ALLOWED
    assert c.post("/api/auth/refresh/").status_code == 200


def test_any_other_number_gets_no_code(limited):
    r = browser().post("/api/auth/otp/request/", {"phone": "9000000222"}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "not_authorized"
    assert "4 authorized mobile numbers" in r.json()["detail"]
    assert not OtpChallenge.objects.filter(phone=OTHER).exists()
    assert LoginEvent.objects.filter(phone=OTHER, kind="otp_request", success=False, detail="not authorized").exists()


def test_a_code_for_another_number_is_refused_even_if_it_is_right(limited):
    from accounts import otp

    code, _ = otp.issue(OTHER, ip=None)  # issued straight from the server, as if the list changed in between
    r = browser().post("/api/auth/otp/verify/", {"phone": OTHER, "code": code}, format="json")
    assert r.status_code == 403
    assert "eq_access" not in r.cookies


def test_a_number_taken_off_the_list_loses_its_session_at_the_next_renewal(limited):
    c = browser()
    assert sign_in(c, ALLOWED).status_code == 200
    limited.LOGIN = {"ALLOW_ONLY": {"+919000000333"}}
    r = c.post("/api/auth/refresh/")
    assert r.status_code == 403 and r.json()["code"] == "not_authorized"


def test_pin_sign_in_on_a_counter_needs_an_authorized_number_too(limited, make_user, make_business, add_member, api):
    owner = make_user("Owner")
    tenant = make_business(owner, "cafe")
    m = add_member(tenant, make_user("Deepa"), "cashier")
    boss = api(owner, tenant)
    loc = boss.get("/api/locations/").json()[0]["id"]
    token = boss.post("/api/devices/", {"name": "C", "kind": "counter", "location": loc}, format="json").json()["token"]
    boss.post(f"/api/members/{m.id}/pin/", {"pin": "1234"}, format="json")
    till = browser()
    roster = till.post("/api/auth/pin/roster/", {"device_token": token}, format="json").json()
    assert roster["members"] == []  # Deepa's number isn't authorized, so she isn't offered
    r = till.post("/api/auth/pin/login/", {"device_token": token, "member_id": str(m.id), "pin": "1234"}, format="json")
    assert r.status_code == 403
    limited.LOGIN = {"ALLOW_ONLY": {m.user.phone}}
    ok = till.post("/api/auth/pin/login/", {"device_token": token, "member_id": str(m.id), "pin": "1234"}, format="json")
    assert ok.status_code == 200


def test_with_no_list_anyone_may_sign_in(settings):
    settings.DEBUG = True
    settings.LOGIN = {"ALLOW_ONLY": set()}
    assert browser().get("/api/auth/access/").json() == {"restricted": False, "numbers": 0, "masked": []}
    assert sign_in(browser(), "9000000999").status_code == 200
