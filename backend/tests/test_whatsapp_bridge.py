"""WhatsApp from the business's own number (the local bridge): link by QR, test it, and bills, the daily report, offers
and invites go out through it once it is linked. Metered like every other message."""

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def bridge(settings, monkeypatch):
    """A stand-in bridge: answers like the real one and records what it was asked to send."""
    from messaging import wpp

    settings.WHATSAPP = {**settings.WHATSAPP, "PROVIDER": "wppconnect", "BRIDGE_URL": "http://bridge.test",
                         "OFFER_GAP_SECONDS": 0}
    state = {"state": "qr", "phone": None, "error": "an old problem"}
    sent = []

    def fake_call(method, path, body=None, timeout=30):
        if path == "/status":
            return dict(state)
        if path == "/qr":
            return {"state": state["state"], "qr": "data:image/png;base64,QR" if state["state"] == "qr" else None}
        if path == "/start":
            return {"state": "starting"}
        if path == "/logout":
            state.update(state="disconnected", phone=None)
            return {"state": "disconnected"}
        if path in ("/send", "/send-file"):  # a bill goes as its PDF, the words as the caption
            if state["state"] != "connected":
                raise wpp.BridgeDown("WhatsApp is not linked.")
            sent.append((body["to"], body.get("text") or body.get("caption")))
            return {"ok": True, "id": f"m{len(sent)}"}
        raise AssertionError(path)

    monkeypatch.setattr(wpp, "_call", fake_call)
    return {"state": state, "sent": sent}


def test_the_owner_links_the_number_by_qr_tests_it_and_can_unlink(shop, api, bridge):  # noqa: F811
    from metering.models import CostEvent

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    assert cashier.get("/api/whatsapp/").status_code == 403  # owners and managers only
    s = owner.get("/api/whatsapp/").json()
    assert s["state"] == "qr" and s["qr"].startswith("data:image/png") and "error" not in s and s["offer_cap"] == 150
    assert owner.post("/api/whatsapp/test/", {"to": "9845012345"}, format="json").status_code == 503  # not linked
    bridge["state"].update(state="connected", phone="919000000902")
    s = owner.get("/api/whatsapp/").json()
    assert s["state"] == "connected" and s["phone"] == "919000000902" and "qr" not in s
    assert owner.post("/api/whatsapp/test/", {"to": "9845012345"}, format="json").json() == {"sent": True}
    assert bridge["sent"][0][0] == "9845012345"
    with tenant_context(shop["tenant"].id):
        assert CostEvent.objects.filter(provider="wppconnect", sku="whatsapp.message").count() == 1
    assert owner.post("/api/whatsapp/logout/").json()["state"] == "disconnected"


def test_when_it_is_off_the_screen_says_so(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    assert owner.get("/api/whatsapp/").json()["state"] == "off"


def test_bills_and_the_daily_report_go_from_the_linked_number(shop, api, bridge):  # noqa: F811
    from home import digest

    bridge["state"].update(state="connected", phone="919000000902")
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    assert owner.get("/api/sales/settings/").json()["whatsapp_ready"] is True
    bill(cashier, shop, [line(shop, "Filter coffee")], customer_phone="98450 99999", customer_name="Ravi Kumar",
         payments=[{"method": "cash", "amount_paise": 4000}])
    to, text = bridge["sent"][-1]
    assert "9845099999" in to.replace(" ", "") and text.startswith("*Chai Point*") and "Ravi" in text
    with tenant_context(shop["tenant"].id):
        assert digest.send("+919845011111", "Today: 1 bill, Rs 40") == "whatsapp"
    assert bridge["sent"][-1] == ("+919845011111", "Today: 1 bill, Rs 40")


def test_a_bill_falls_back_to_the_till_link_when_the_phone_drops(shop, api, bridge, monkeypatch):  # noqa: F811
    from messaging import wpp

    bridge["state"].update(state="connected", phone="919000000902")
    cashier = api(shop["cashier"], shop["tenant"])
    paid = bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}],
                customer_name="Asha").json()["order"]

    def down(*a, **k):
        raise wpp.BridgeDown("WhatsApp is not linked.")

    monkeypatch.setattr(wpp, "send_message", down)
    r = cashier.post(f"/api/orders/{paid['id']}/send-bill/", {"phone": "98450 12345"}, format="json").json()
    assert r["sent"] is False and r["wa_url"].startswith("https://wa.me/919845012345")  # the till sends it instead
    assert r["status"] == "failed" and "not linked" in r["status_note"]  # and it says what really happened


def test_the_owners_sign_in_code_goes_on_whatsapp_and_others_get_it_filled_in(bridge, settings):
    from .test_auth import browser

    settings.DEBUG = True
    settings.OTP = {**settings.OTP, "DEV_ECHO": True, "WHATSAPP_NUMBERS": {"+919845012345"}}
    bridge["state"].update(state="connected", phone="919000000902")
    sent = browser().post("/api/auth/otp/request/", {"phone": "98450 12345"}, format="json").json()
    assert sent["sent"] is True and sent["via"] == "whatsapp" and "dev_code" not in sent  # only on their WhatsApp
    to, text = bridge["sent"][-1]
    assert to == "+919845012345" and "is your Vidhura sign-in code" in text
    code = text.split(" ")[0]
    ok = browser().post("/api/auth/otp/verify/", {"phone": "+919845012345", "code": code}, format="json")
    assert ok.status_code == 200
    other = browser().post("/api/auth/otp/request/", {"phone": "98450 67890"}, format="json").json()
    assert len(other["dev_code"]) == 6  # everyone else: filled in on screen
    bridge["state"].update(state="qr", phone=None)  # the phone dropped: the owner isn't locked out
    fallback = browser().post("/api/auth/otp/request/", {"phone": "98450 12345"}, format="json").json()
    assert len(fallback["dev_code"]) == 6


def test_an_allow_list_keeps_demo_messages_away_from_made_up_numbers(shop, api, bridge, settings):  # noqa: F811
    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": {"9449000001"}}
    bridge["state"].update(state="connected", phone="919000000902")
    cashier = api(shop["cashier"], shop["tenant"])
    paid = bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}],
                customer_name="Asha").json()["order"]
    r = cashier.post(f"/api/orders/{paid['id']}/send-bill/", {"phone": "98450 12345"}, format="json").json()
    assert r["sent"] is False and not bridge["sent"]  # held back: the till's WhatsApp link instead
    assert r["status"] == "held" and "allow-list" in r["status_note"] and r["wa_url"]
    # A number that isn't this bill's customer's is never messaged (the till can still send it from the device).
    r = cashier.post(f"/api/orders/{paid['id']}/send-bill/", {"phone": "94490 00001"}, format="json").json()
    assert r["sent"] is False and r["status"] == "failed" and "isn't one of" in r["status_note"] and not bridge["sent"]
    # A number on the list: the bill goes on its own after payment, logged with WhatsApp's own status...
    mine = bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "cash", "amount_paise": 11000}],
                customer_phone="94490 00001", customer_name="Meera").json()["order"]
    assert len(bridge["sent"]) == 1 and bridge["sent"][-1][0].endswith("9449000001")
    # ...and sending it again a moment later is that same message, not a second one.
    r = cashier.post(f"/api/orders/{mine['id']}/send-bill/", {"phone": "94490 00001"}, format="json").json()
    assert r["sent"] is True and "already went" in r["status_note"] and len(bridge["sent"]) == 1
