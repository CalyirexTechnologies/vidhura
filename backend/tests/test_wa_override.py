"""WhatsApp outside the test allow-list, only with the owner's yes; and the bill as a picture with a short caption.

The override skips the allow-list and nothing else: consent for offers, the duplicate guard and the preview's
fingerprint still hold. Only the owner (or an admin) may use it, and every use is in the audit log. The bill goes as
the app's own styled card (a PNG from the headless browser), falling back to the PDF when that can't be made."""

import base64

import pytest

from core.context import tenant_context

from .test_customer_messaging import FIRST, add_rahul, bridge  # noqa: F401
from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def _paid(owner, cashier, shop):  # noqa: F811
    assert owner.patch("/api/sales/settings/", {"whatsapp_bills": False}, format="json").status_code == 200
    return bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="9876543210",
                payments=[{"method": "upi", "amount_paise": 11000}]).json()["order"]


def _audits(shop, action):  # noqa: F811
    from audit.models import AuditLog

    with tenant_context(shop["tenant"].id):
        return list(AuditLog.objects.filter(action=action).values_list("summary", flat=True))


def test_held_by_the_allow_list_the_owner_may_send_anyway(shop, api, bridge):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    rahul = add_rahul(owner).json()
    paid = _paid(owner, cashier, shop)
    held = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "1"},
                      format="json").json()
    assert held["status"] == "held" and held["sent"] is False and held["can_override"] is True
    assert "isn't on your WhatsApp allow-list" in held["status_note"] and "send anyway" in held["status_note"]
    assert bridge["sent"] == []
    # The owner said yes: the same bill to the same number, and only the allow-list is skipped.
    sent = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "1",
                                                   "allow_unlisted": True}, format="json").json()
    assert sent["sent"] is True and sent["allowlist_override"] is True and "can_override" not in sent
    assert "owner confirmed" in sent["status_note"]
    assert len(bridge["sent"]) == 1 and bridge["sent"][0]["to"] == FIRST
    audit = _audits(shop, "whatsapp.allowlist_override")
    assert len(audit) == 1 and "Sent outside the allow-list to +91" in audit[0] and "43210" in audit[0]
    assert "(owner confirmed)" in audit[0] and "98765" not in audit[0]  # the number masked
    log = owner.get("/api/messages/", {"customer": rahul["id"]}).json()
    assert log[0]["allowlist_override"] is True
    # The duplicate guard still holds with the override.
    again = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "1",
                                                    "allow_unlisted": True}, format="json")
    assert again.status_code == 409 and len(bridge["sent"]) == 1


def test_only_the_owner_may_send_outside_the_allow_list(shop, api, bridge):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    paid = _paid(owner, cashier, shop)
    held = cashier.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "3210"},
                        format="json").json()
    assert held["status"] == "held" and "can_override" not in held  # a cashier is never offered it
    r = cashier.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "3210",
                                                  "allow_unlisted": True}, format="json")
    assert r.status_code == 403 and "Only the owner can send outside the allow-list" in str(r.json())
    r = cashier.post(f"/api/orders/{paid['id']}/send-bill/", {"phone": "9876543210", "allow_unlisted": True},
                     format="json")
    assert r.status_code == 403 and bridge["sent"] == []
    assert _audits(shop, "whatsapp.allowlist_override") == []


def test_the_till_offers_send_anyway_to_the_owner(shop, api, bridge):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    paid = _paid(owner, cashier, shop)
    held = owner.post(f"/api/orders/{paid['id']}/send-bill/", {"phone": "9876543210"}, format="json").json()
    assert held["status"] == "held" and held["can_override"] is True and "send anyway" in held["status_note"]
    assert "http" not in held["message"]  # no LAN or dev address in the words
    sent = owner.post(f"/api/orders/{paid['id']}/send-bill/", {"phone": "9876543210", "allow_unlisted": True},
                      format="json").json()
    assert sent["sent"] is True and "can_override" not in sent and len(bridge["sent"]) == 1
    assert len(_audits(shop, "whatsapp.allowlist_override")) == 1


def test_the_override_never_skips_consent_for_offers(shop, api, bridge):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    rahul = add_rahul(owner).json()
    r = owner.post(f"/api/customers/{rahul['id']}/send-message/",
                   {"channel": "whatsapp", "to": "1", "template": "Special offer", "allow_unlisted": True},
                   format="json")
    assert r.status_code == 400 and "agreed to get offers" in str(r.json()) and bridge["sent"] == []
    # A reminder (transactional) does go, with the owner's yes.
    ok = owner.post(f"/api/customers/{rahul['id']}/send-message/",
                    {"channel": "whatsapp", "to": "1", "text": "Your order is ready.", "allow_unlisted": True},
                    format="json").json()
    assert ok["sent"] is True and len(bridge["sent"]) == 1


def test_the_bill_goes_as_a_picture_with_a_short_caption(shop, api, bridge, settings, monkeypatch):  # noqa: F811
    from messaging import billcard

    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 4000
    monkeypatch.setattr(billcard, "browser", lambda: "C:/fake/msedge.exe")
    monkeypatch.setattr(billcard, "page_answers", lambda token: True)
    monkeypatch.setattr(billcard, "_cache_dir", lambda: settings_dir)
    import tempfile
    from pathlib import Path

    settings_dir = Path(tempfile.mkdtemp())
    calls = []

    class FakeEdge:
        def __init__(self, args, **kw):
            calls.append(args)
            shot = next(a for a in args if a.startswith("--screenshot=")).split("=", 1)[1]
            assert any("?card=1" in a for a in args) and "--headless=new" in args
            Path(shot).write_bytes(png)

        def kill(self):
            pass

    monkeypatch.setattr(billcard.subprocess, "Popen", FakeEdge)
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    paid = _paid(owner, cashier, shop)
    sent = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "1"},
                      format="json").json()
    assert sent["sent"] is True and sent["attachments"][0]["file"].endswith(".png")
    s = bridge["sent"][-1]
    assert s["filename"].endswith(".png") and s["base64"].startswith("data:image/png;base64,")
    assert base64.b64decode(s["base64"].split(",", 1)[1]) == png
    cap = s["caption"]
    assert cap.splitlines()[0] == "*Chai Point* \u2615" and "Thank you for visiting, Rahul!" in cap
    assert f"Bill {paid['bill_number']}" in cap and "*\u20b9110* paid by UPI" in cap
    assert "http" not in cap and len(cap) < 300  # no LAN, dev or long link
    # Kept per bill: the next send of the same bill doesn't open the browser again.
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        assert billcard.image(Order.objects.get(id=paid["id"])) == png
    assert len(calls) == 1


def test_a_failed_picture_falls_back_to_the_pdf(shop, api, bridge, settings, monkeypatch):  # noqa: F811
    from messaging import billcard

    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    monkeypatch.setattr(billcard, "browser", lambda: "C:/fake/msedge.exe")
    monkeypatch.setattr(billcard, "page_answers", lambda token: True)

    def broken(*a, **kw):
        raise OSError("the browser crashed")

    monkeypatch.setattr(billcard.subprocess, "Popen", broken)
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    paid = _paid(owner, cashier, shop)
    sent = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "1"},
                      format="json").json()
    assert sent["sent"] is True
    s = bridge["sent"][-1]
    assert s["filename"].endswith(".pdf") and base64.b64decode(s["base64"].split(",", 1)[1]).startswith(b"%PDF")


def test_links_only_when_the_address_is_public(settings):
    from messaging.billcard import is_public, public_base

    for private in ("http://10.0.0.12:5173", "http://192.168.1.4:5173", "http://127.0.0.1:5173",
                    "http://localhost:5173", "http://172.20.0.3", "http://shop.local"):
        assert not is_public(private), private
    assert is_public("https://app.vidhura.in") and is_public("http://49.37.10.2")
    settings.WEB_URL = "http://10.0.0.12:5173"
    assert public_base() == ""
    settings.WEB_URL = "https://app.vidhura.in"
    assert public_base() == "https://app.vidhura.in"


def test_by_voice_send_anyway_needs_the_question_and_the_owners_yes(shop, api, bridge):  # noqa: F811
    from .test_customer_messaging import tool

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    rahul = add_rahul(owner).json()
    r = tool(owner, "prepare_operation", operation_id="customers_send_message_create", path_params={"id": rahul["id"]},
             body={"channel": "whatsapp", "to": "1", "text": "Your order is ready."}, summary="Send to Rahul")
    held = tool(owner, "confirm_action", action_id=r["actions"][0]["id"])
    assert "send anyway" in held["output"]["error"].lower() and bridge["sent"] == []
    # The owner said yes to "Send it anyway?": the card says it goes outside the allow-list before the yes.
    r = tool(owner, "prepare_operation", operation_id="customers_send_message_create", path_params={"id": rahul["id"]},
             body={"channel": "whatsapp", "to": "1", "text": "Your order is ready.", "allow_unlisted": True},
             summary="Send to Rahul on +91 98765 43210", recipients=FIRST)
    action = r["actions"][0]
    rows = {row["label"]: row["value"] for row in action["params"]["rows"]}
    assert rows["Outside the allow-list"] == "Yes" and "outside the allow-list" in action["summary"]
    done = tool(owner, "confirm_action", action_id=action["id"])
    assert done["output"]["status"] == "done" and [s["to"] for s in bridge["sent"]] == [FIRST]
    # Anyone else is refused before anything is prepared.
    paid = _paid(owner, cashier, shop)
    r = tool(cashier, "prepare_operation", operation_id="messages_send_bill_create",
             body={"order": paid["id"], "channel": "whatsapp", "to": "3210", "allow_unlisted": True},
             recipients="3210")
    assert "Only the owner can send outside the allow-list" in r["output"]["error"] and len(bridge["sent"]) == 1


def test_no_picture_when_the_bill_page_isnt_answering(shop, api, bridge, settings, monkeypatch):  # noqa: F811
    from messaging import billcard

    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    monkeypatch.setattr(billcard, "browser", lambda: "C:/fake/msedge.exe")
    monkeypatch.setattr(billcard, "page_answers", lambda token: False)

    def never(*a, **kw):
        raise AssertionError("the browser must not be opened")

    monkeypatch.setattr(billcard.subprocess, "Popen", never)
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    paid = _paid(owner, cashier, shop)
    sent = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "1"},
                      format="json").json()
    assert sent["sent"] is True and bridge["sent"][-1]["filename"].endswith(".pdf")
