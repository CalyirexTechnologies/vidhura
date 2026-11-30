"""Customers with several numbers, linked to their outlet and services, and one-to-one WhatsApp and email messages:
templates, a preview of exactly what goes to exactly whom, the send, and what really happened. Nothing is ever shown
as sent when it was held back or failed, and a message never goes to a number that isn't the customer's."""

import base64
import json

import pytest
from django.core import mail

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db

FIRST, SECOND, STRANGER = "+919876543210", "+919845065724", "+919811122233"


@pytest.fixture
def bridge(settings, monkeypatch):
    """A stand-in WhatsApp bridge, linked, with only SECOND on the allow-list. Records every send."""
    from messaging import wpp

    settings.WHATSAPP = {**settings.WHATSAPP, "PROVIDER": "wppconnect", "BRIDGE_URL": "http://bridge.test",
                         "ALLOW_ONLY": {SECOND[-10:]}}
    state = {"state": "connected", "phone": "919000000902", "ack": 1, "later_ack": 3, "down": ""}
    sent = []

    def fake_call(method, path, body=None, timeout=30):
        if path == "/status":
            return {"state": state["state"], "phone": state["phone"]}
        if path in ("/send", "/send-file"):
            if state["down"]:
                raise wpp.BridgeDown(state["down"])
            sent.append({"path": path, **body})
            return {"ok": True, "id": f"true_{body['to'][1:]}@c.us_M{len(sent)}", "ack": state["ack"]}
        if path.startswith("/message?id="):
            return {"id": path.split("=", 1)[1], "ack": state["later_ack"]}
        raise AssertionError(path)

    monkeypatch.setattr(wpp, "_call", fake_call)
    return {"state": state, "sent": sent}


@pytest.fixture
def gmail(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "cafe@example.com", "app-password"


def add_rahul(client, **extra):
    body = {"name": "Rahul Sharma", "phone": "98765 43210", "email": "Rahul@Example.com",
            "other_phones": [{"phone": "9845065724", "label": "whatsapp"}], **extra}
    return client.post("/api/customers/", body, format="json")


def tool(client, name, **args):
    r = client.post("/api/ai/realtime/tool/", {"name": name, "arguments": json.dumps(args)}, format="json")
    assert r.status_code == 200, r.content
    return r.json()


def test_a_new_customer_is_saved_linked_to_the_outlet_and_ready_everywhere(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    r = add_rahul(owner)
    assert r.status_code == 201, r.json()
    c = r.json()
    assert c["phone"] == FIRST and c["email"] == "rahul@example.com" and c["source"] == "manual"
    assert c["home_location"] == str(shop["location"].id) and c["home_location_name"] == shop["location"].name
    assert [(p["phone"], p["position"], p["primary"]) for p in c["phones"]] == [(FIRST, 1, True), (SECOND, 2, False)]
    assert {"billing", "whatsapp", "email", "udhaar"} <= set(c["ready_for"])
    # Found by any number, by email or by name, and saved for good.
    assert owner.post("/api/customers/lookup/", {"phone": "98450 65724"}, format="json").json()["id"] == c["id"]
    for q in ("65724", "rahul@exa", "Sharma"):
        assert [x["id"] for x in owner.get("/api/customers/", {"q": q}).json()] == [c["id"]], q
    detail = owner.get(f"/api/customers/{c['id']}/").json()
    assert detail["messages"] == [] and detail["services"] == []
    with tenant_context(shop["tenant"].id):
        from audit.models import AuditLog

        assert AuditLog.objects.filter(action="customer.created", entity_id=c["id"]).exists()
    # Straight away usable in billing: a bill with his second number is his, not a new customer.
    cashier = api(shop["cashier"], shop["tenant"])
    paid = bill(cashier, shop, [line(shop, "Filter coffee")], customer_phone="9845065724",
                payments=[{"method": "cash", "amount_paise": 4000}])
    assert paid.status_code == 201, paid.json()
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer

        assert Customer.objects.count() == 1 and Customer.objects.get().visits == 1


def test_duplicates_are_refused_with_the_existing_record(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    rahul = add_rahul(owner).json()
    for body, what in (({"name": "R", "phone": "+91 98765 43210"}, "number +91 98765 43210"),
                       ({"name": "R", "phone": "9845065724"}, "number +91 98450 65724"),
                       ({"name": "R", "phone": "9811122233", "email": "RAHUL@example.com"}, "email rahul@example.com"),
                       ({"name": "R", "phone": "9811122233", "other_phones": [{"phone": "9876543210"}]},
                        "number +91 98765 43210")):
        r = owner.post("/api/customers/", body, format="json")
        assert r.status_code == 409, body
        assert r.json()["existing"]["id"] == rahul["id"] and what in r.json()["detail"], r.json()
    other = owner.post("/api/customers/", {"name": "Priya", "phone": "9811122233"}, format="json").json()
    assert owner.post(f"/api/customers/{other['id']}/add-phone/", {"phone": "9876543210"},
                      format="json").status_code == 409
    r = owner.patch(f"/api/customers/{other['id']}/", {"other_phones": [{"phone": "9845065724"}]}, format="json")
    assert r.status_code == 409 and r.json()["existing"]["id"] == rahul["id"]
    assert owner.patch(f"/api/customers/{other['id']}/", {"email": "rahul@example.com"},
                       format="json").status_code == 409
    # His own numbers can be reordered: the second becomes the main one, the old main one stays.
    r = owner.post(f"/api/customers/{rahul['id']}/add-phone/", {"phone": "9845065724", "primary": True}, format="json")
    assert r.status_code == 200 and [p["phone"] for p in r.json()["phones"]] == [SECOND, FIRST]
    r = owner.post(f"/api/customers/{rahul['id']}/remove-phone/", {"phone": FIRST}, format="json")
    assert [p["phone"] for p in r.json()["phones"]] == [SECOND]
    assert owner.post(f"/api/customers/{rahul['id']}/remove-phone/", {"phone": SECOND},
                      format="json").status_code == 400  # never left without a number


def test_services_link_by_hand_and_on_their_own_from_a_paid_bill(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from catalog.models import Item

        massage = Item.objects.create(name="Head massage", kind="service", price_paise=30000, tax_bp=1800)
        plan = Item.objects.create(name="Monthly plan", kind="service", price_paise=150000, tax_bp=1800)
    r = bill(cashier, shop, [{"item": str(massage.id), "qty": 1}], customer_phone="9811122233", customer_name="Meena",
             payments=[{"method": "cash", "amount_paise": 30000}])
    assert r.status_code == 201, r.json()
    meena = owner.get("/api/customers/", {"q": "Meena"}).json()[0]
    assert meena["source"] == "billing" and meena["home_location"] == str(shop["location"].id)
    assert [(s["name"], s["source"], s["times"]) for s in meena["services"]] == [("Head massage", "billing", 1)]
    r = owner.post(f"/api/customers/{meena['id']}/link-service/", {"item": str(plan.id), "note": "From December"},
                   format="json")
    assert r.status_code == 200 and {s["name"] for s in r.json()["services"]} == {"Head massage", "Monthly plan"}
    r = owner.post(f"/api/customers/{meena['id']}/unlink-service/", {"item": str(plan.id)}, format="json")
    assert [s["name"] for s in r.json()["services"]] == ["Head massage"]


def test_templates_come_ready_and_new_ones_are_checked(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    names = {t["name"]: t for t in owner.get("/api/message-templates/").json()}
    assert {"Payment reminder", "Thank you and bill", "Appointment reminder", "Special offer"} <= set(names)
    assert names["Special offer"]["purpose"] == "promotional" and names["Thank you and bill"]["attach_bill"]
    bad = owner.post("/api/message-templates/", {"name": "Diwali", "body": "Hi {nmae}!"}, format="json")
    assert bad.status_code == 400 and "{nmae}" in bad.json()["body"][0]
    dup = owner.post("/api/message-templates/", {"name": "payment reminder", "body": "Hi"}, format="json")
    assert dup.status_code == 400
    made = owner.post("/api/message-templates/", {"name": "Diwali wishes", "channel": "whatsapp",
                                                  "body": "Happy Diwali {name}, from all of us at {business}!"},
                      format="json")
    assert made.status_code == 201 and made.json()["placeholders"] == ["business", "name"]
    tid = made.json()["id"]
    assert owner.patch(f"/api/message-templates/{tid}/", {"body": "Happy Diwali {name}!"},
                       format="json").status_code == 200
    offer = names["Special offer"]["id"]
    assert owner.delete(f"/api/message-templates/{offer}/").status_code == 204
    assert "Special offer" not in {t["name"] for t in owner.get("/api/message-templates/").json()}  # not re-added
    assert {p["name"] for p in owner.get("/api/message-templates/placeholders/").json()} >= {"name", "amount_due"}


def test_preview_asks_which_number_and_fills_in_the_customer(shop, api, bridge):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    rahul = add_rahul(owner).json()
    owner.post(f"/api/customers/{rahul['id']}/collect/", {}, format="json")  # nothing owed: refused, fine
    url = f"/api/customers/{rahul['id']}/message-preview/"
    p = owner.get(url, {"channel": "whatsapp", "template": "payment reminder"}).json()
    assert p["needs_choice"] and not p["can_send"] and p["to"] == ""
    assert [(c["to"], c["position"], c["allowed"]) for c in p["choices"]] == [(FIRST, 1, False), (SECOND, 2, True)]
    assert "+91 98765 43210" in p["blocked"] and "+91 98450 65724" in p["blocked"]
    p = owner.get(url, {"channel": "whatsapp", "template": "payment reminder", "to": "first"}).json()
    assert p["to"] == FIRST and any("allow-list" in w for w in p["warnings"]) and p["can_send"]
    p = owner.get(url, {"channel": "whatsapp", "template": "Payment reminder", "to": "2"}).json()
    assert p["to"] == SECOND and p["to_label"] == "number 2" and p["can_send"] and p["fingerprint"]
    # The WhatsApp frame: the business in bold on top, then the template's words unchanged.
    assert p["text"].startswith("*Chai Point*") and "Hi Rahul, this is a gentle reminder from Chai Point: ₹0 is due" in p["text"]
    assert p["sends_via"] == "WhatsApp from +91 90000 00902" and p["template"]["name"] == "Payment reminder"
    # Never a number that isn't his.
    r = owner.get(url, {"channel": "whatsapp", "template": "payment reminder", "to": "9811122233"})
    assert r.status_code == 400 and "isn't one of Rahul Sharma's numbers" in str(r.json()["to"])
    r = owner.get(url, {"channel": "email", "to": "someone@else.com", "text": "Hi"})
    assert r.status_code == 400
    assert bridge["sent"] == []  # a preview sends nothing


def test_whatsapp_send_allow_list_held_wrong_number_refused_and_status_refreshed(shop, api, bridge):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    rahul = add_rahul(owner).json()
    url = f"/api/customers/{rahul['id']}/send-message/"
    base = {"channel": "whatsapp", "template": "payment reminder", "text": "Vidhura test: hello {name}"}

    assert owner.post(url, {**base}, format="json").status_code == 400  # no number chosen
    r = owner.post(url, {**base, "to": "9811122233"}, format="json")  # not his number
    assert r.status_code == 400 and bridge["sent"] == []

    held = owner.post(url, {**base, "to": "1"}, format="json").json()  # the first number: not on the allow-list
    assert held["sent"] is False and held["status"] == "held" and "allow-list" in held["error"]
    assert held["to"] == FIRST and bridge["sent"] == []

    r = owner.post(url, {**base, "to": "2"}, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    sent = r.json()
    assert sent["sent"] is True and sent["status"] == "sent" and sent["to"] == SECOND and sent["ack"] == 1
    assert sent["body"].splitlines() == ["*Chai Point*", "", "Vidhura test: hello Rahul"]  # the owner's words unchanged
    assert sent["provider_id"].endswith("_M1")
    assert [s["to"] for s in bridge["sent"]] == [SECOND]
    again = owner.post(url, {**base, "to": "2"}, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    assert again.json()["id"] == sent["id"] and again["Idempotent-Replay"] == "true" and len(bridge["sent"]) == 1
    dupe = owner.post(url, {**base, "to": "2"}, format="json", HTTP_IDEMPOTENCY_KEY="k-2")
    assert dupe.status_code == 409 and len(bridge["sent"]) == 1  # the same words twice in two minutes

    # Ticks move on when looked at again (read), and the history shows exactly what happened.
    read = owner.get(f"/api/messages/{sent['id']}/").json()
    assert read["status"] == "read" and read["read_at"] and read["delivered_at"] and "blue ticks" in read["status_note"]
    history = owner.get(f"/api/customers/{rahul['id']}/messages/").json()
    assert [(m["status"], m["to"]) for m in history] == [("read", SECOND), ("held", FIRST)]

    bridge["state"]["down"] = "WhatsApp is not linked."
    failed = owner.post(url, {**base, "text": "Vidhura test: second try", "to": SECOND}, format="json").json()
    assert failed["sent"] is False and failed["status"] == "failed" and failed["error"] == "WhatsApp is not linked."
    with tenant_context(shop["tenant"].id):
        from audit.models import AuditLog
        from messaging.models import CustomerMessage

        assert CustomerMessage.objects.filter(status="sent").count() == 0  # nothing failed is marked sent
        assert set(AuditLog.objects.filter(action__startswith="customer.message_").values_list("action", flat=True)) \
            == {"customer.message_sent", "customer.message_held", "customer.message_failed"}


def test_offers_need_consent_but_reminders_dont(shop, api, bridge, settings):  # noqa: F811
    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    owner = api(shop["owner"], shop["tenant"])
    rahul = add_rahul(owner).json()
    url = f"/api/customers/{rahul['id']}/send-message/"
    r = owner.post(url, {"channel": "whatsapp", "to": "1", "template": "Special offer"}, format="json")
    assert r.status_code == 400 and "hasn't agreed to get offers" in r.json()["detail"]
    r = owner.post(url, {"channel": "whatsapp", "to": "1", "text": "20% off today", "purpose": "promotional"},
                   format="json")
    assert r.status_code == 400 and bridge["sent"] == []
    owner.patch(f"/api/customers/{rahul['id']}/", {"marketing_opt_in": True}, format="json")
    assert owner.post(url, {"channel": "whatsapp", "to": "1", "template": "Special offer"},
                      format="json").json()["sent"] is True


def test_email_is_held_until_set_up_then_sent_with_the_bill_attached(shop, api, settings):  # noqa: F811
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "", ""
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    rahul = add_rahul(owner).json()
    paid = bill(cashier, shop, [line(shop, "Masala dosa", 2)], customer_phone="9876543210",
                payments=[{"method": "upi", "amount_paise": 22000}]).json()["order"]
    url = f"/api/customers/{rahul['id']}/send-message/"
    held = owner.post(url, {"channel": "email", "to": "rahul@example.com", "template": "Thank you and bill"},
                      format="json").json()
    assert held["sent"] is False and held["status"] == "held" and "SMTP_USER" in held["error"]
    assert mail.outbox == []

    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "cafe@example.com", "app-password"
    preview = owner.get(f"/api/customers/{rahul['id']}/message-preview/",
                        {"channel": "email", "template": "Thank you and bill"}).json()
    assert preview["attachments"][0]["bill_number"] == paid["bill_number"] and preview["subject"].startswith("Your bill")
    r = owner.post(url, {"channel": "email", "to": "rahul@example.com", "template": "Thank you and bill",
                         "fingerprint": preview["fingerprint"]}, format="json").json()
    assert r["sent"] is True and r["status"] == "sent" and r["provider_id"].startswith("<")
    assert "mail server" in r["status_note"]  # accepted, not "delivered": SMTP can't tell
    out = mail.outbox[0]
    assert out.to == ["rahul@example.com"] and out.from_email == "Chai Point <cafe@example.com>"
    assert paid["bill_number"] in out.body and out.extra_headers["Message-ID"] == r["provider_id"]
    name, content, mimetype = out.attachments[0]
    assert mimetype == "application/pdf" and content.startswith(b"%PDF-1.4") and paid["bill_number"].encode() in content

    # A bill that isn't his can't be attached; a stale preview is refused; a mail server error is a failure.
    other = bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}])
    r = owner.post(url, {"channel": "email", "to": "rahul@example.com", "text": "Hi", "bill": other.json()["order"]["id"]},
                   format="json")
    assert r.status_code == 400 and "isn't one of" in str(r.json()["bill"])
    r = owner.post(url, {"channel": "email", "to": "rahul@example.com", "text": "Hello again", "fingerprint": "stale"},
                   format="json")
    assert r.status_code == 409

    from django.core.mail import EmailMultiAlternatives

    def refuse(self, fail_silently=False):
        raise OSError("550 mailbox unavailable")

    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    import unittest.mock

    with unittest.mock.patch.object(EmailMultiAlternatives, "send", refuse):
        bad = owner.post(url, {"channel": "email", "to": "rahul@example.com", "text": "Hello there"},
                         format="json").json()
    assert bad["sent"] is False and bad["status"] == "failed" and "550" in bad["error"]


def test_bill_goes_on_whatsapp_as_a_pdf_with_the_message_as_caption(shop, api, bridge, settings):  # noqa: F811
    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    rahul = add_rahul(owner).json()
    bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="9876543210",
         payments=[{"method": "cash", "amount_paise": 11000}])
    # The bill went on its own after payment, through the customer's message log: the PDF, the words as its caption.
    s = bridge["sent"][-1]
    assert s["path"] == "/send-file" and s["to"] == FIRST and s["filename"].endswith(".pdf")
    log = owner.get("/api/messages/", {"customer": rahul["id"]}).json()
    assert log[0]["template_name"] == "Thank you and bill" and log[0]["status"] == "sent"
    # The same message again within two minutes is refused, never a second copy on the customer's phone.
    again = owner.post(f"/api/customers/{rahul['id']}/send-message/",
                       {"channel": "whatsapp", "to": "1", "template": "Thank you and bill"}, format="json")
    assert again.status_code == 409 and "less than two minutes ago" in str(again.json())
    assert len(bridge["sent"]) == 1
    # No browser for the picture here, so the PDF went, with the bill's short caption (no LAN or long link).
    assert s["caption"].startswith("*Chai Point*") and "Thank you for visiting, Rahul!" in s["caption"]
    assert "*₹110* paid by cash" in s["caption"] and "http" not in s["caption"]
    assert base64.b64decode(s["base64"].split(",", 1)[1]).startswith(b"%PDF")


def test_only_people_who_may_see_numbers_send_messages(shop, api, bridge):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    rahul = add_rahul(owner).json()
    with tenant_context(shop["tenant"].id):
        from access.policy import effective_permissions
        from tenancy.models import Membership
        from tenancy.services import enabled_modules

        m = Membership.objects.get(user=shop["cashier"])
        allowed = "customers.contact.view" in effective_permissions(m.role.permissions, enabled_modules())
    cashier = api(shop["cashier"], shop["tenant"])
    r = cashier.post(f"/api/customers/{rahul['id']}/send-message/", {"channel": "whatsapp", "to": "2", "text": "Hi"},
                     format="json")
    assert (r.status_code == 403) is not allowed


def test_the_whole_conversation_by_voice_uses_the_same_backend(shop, api, bridge):  # noqa: F811
    from ai import operations

    reg = operations.registry()
    assert reg["customers_send_message_create"].sends == "message" and reg["customers_send_message_create"].module == "customers"
    assert reg["customers_message_preview_retrieve"].method == "GET"
    assert {"channel", "to", "template", "bill"} <= {q.name for q in reg["customers_message_preview_retrieve"].query}
    assert reg["message_templates_create"].module == "customers"
    owner = api(shop["owner"], shop["tenant"])

    # "Add a new customer named Rahul Sharma, phone 9876543210, email rahul@example.com."
    found = tool(owner, "find_operations", query="add a new customer")["output"]["operations"]
    assert found[0]["operation_id"] == "customers_create" and "other_phones" in found[0]["inputs"]
    r = tool(owner, "prepare_operation", operation_id="customers_create", summary="Add Rahul Sharma",
             body={"name": "Rahul Sharma", "phone": "9876543210", "email": "rahul@example.com",
                   "other_phones": [{"phone": "9845065724"}]})
    rows = {row["label"]: row["value"] for row in r["actions"][0]["params"]["rows"]}
    assert rows["Phone"] == FIRST and rows["Other numbers"] == "9845065724"
    done = tool(owner, "confirm_action", action_id=r["actions"][0]["id"])
    assert done["output"]["status"] == "done", done
    rahul = tool(owner, "read", operation_id="customers_list", match="rahul")["output"]["rows"][0]
    assert rahul["source"] == "vidhura"

    # "Send Rahul the payment reminder on WhatsApp." -> which number? -> "the second one" -> preview -> yes.
    found = tool(owner, "find_operations", query="send Rahul a WhatsApp payment reminder")["output"]["operations"]
    ids = [o["operation_id"] for o in found]
    assert "customers_send_message_create" in ids and "customers_message_preview_retrieve" in ids
    ask = tool(owner, "read", operation_id="customers_message_preview_retrieve", path_params={"id": rahul["id"]},
               query={"channel": "whatsapp", "template": "payment reminder"})["output"]["data"]
    assert ask["needs_choice"] is True and "Ask which number" in ask["next"]
    ready = tool(owner, "read", operation_id="customers_message_preview_retrieve", path_params={"id": rahul["id"]},
                 query={"channel": "whatsapp", "template": "payment reminder", "to": "2"})["output"]["data"]
    assert ready["can_send"] is True and ready["to"] == SECOND
    r = tool(owner, "prepare_operation", operation_id="customers_send_message_create", path_params={"id": rahul["id"]},
             body={"channel": "whatsapp", "to": SECOND, "template": "payment reminder"},
             summary="Send Rahul the payment reminder on WhatsApp")
    out, action = r["output"], r["actions"][0]
    assert out["sends_messages"] == "message" and out["recipients"] == SECOND and bridge["sent"] == []
    rows = {row["label"]: row["value"] for row in action["params"]["rows"]}
    assert rows["Customer"] == "Rahul Sharma" and rows["To"] == SECOND and rows["Send by"] == "whatsapp"
    done = tool(owner, "confirm_action", action_id=action["id"])
    assert done["output"]["status"] == "done" and [s["to"] for s in bridge["sent"]] == [SECOND]

    # The first number is held back by the allow-list: Vidhura says so, and never says it was sent.
    r = tool(owner, "prepare_operation", operation_id="customers_send_message_create", path_params={"id": rahul["id"]},
             body={"channel": "whatsapp", "to": "1", "text": "Vidhura test: first number"}, summary="Send to Rahul")
    held = tool(owner, "confirm_action", action_id=r["actions"][0]["id"])
    assert "held back" in held["output"]["error"].lower() and held["actions"][0]["status"] == "failed"
    assert len(bridge["sent"]) == 1
    history = tool(owner, "read", operation_id="customers_messages_list", path_params={"id": rahul["id"]})["output"]
    assert [row["status"] for row in history["rows"]] == ["held", "sent"]  # ticks are re-checked after 5 s


def test_a_paid_bill_goes_to_its_own_customer_tracked_like_any_message(shop, api, bridge, settings):  # noqa: F811
    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    # Bills not sent on their own here, so this one is sent by hand below.
    assert owner.patch("/api/sales/settings/", {"whatsapp_bills": False}, format="json").status_code == 200
    paid = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="9876543210",
                payments=[{"method": "cash", "amount_paise": 11000}]).json()["order"]
    before = len(bridge["sent"])
    p = cashier.get("/api/messages/bill-preview/", {"order": paid["id"], "channel": "whatsapp"}).json()
    assert p["needs_choice"] and p["attachments"][0]["bill_number"] == paid["bill_number"]
    p = cashier.get("/api/messages/bill-preview/", {"order": paid["id"], "channel": "whatsapp", "to": "ending 3210"}).json()
    assert p["can_send"] and p["to"].endswith("43210") and paid["bill_number"] in p["text"] and "http" not in p["text"]
    r = cashier.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "9811122233"},
                     format="json")
    assert r.status_code == 400 and len(bridge["sent"]) == before  # never a number that isn't the bill's customer's
    sent = cashier.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp", "to": "3210",
                                                     "fingerprint": p["fingerprint"]}, format="json").json()
    assert sent["sent"] is True and sent["status"] == "sent" and sent["template_name"] == "Thank you and bill"
    s = bridge["sent"][-1]
    assert s["path"] == "/send-file" and s["to"] == FIRST and s["filename"].endswith(".pdf")
    bridge["state"]["later_ack"] = 2
    assert owner.get(f"/api/messages/{sent['id']}/").json()["status"] == "delivered"
    # Email: held until it is set up, and it says so.
    held = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "email", "to": "rahul@example.com"},
                      format="json").json()
    assert held["sent"] is False and held["status"] == "held"
    # A walk-in bill with no customer can't be sent until it has one.
    walk_in = bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}])
    r = owner.post("/api/messages/send-bill/", {"order": walk_in.json()["order"]["id"], "channel": "whatsapp", "to": "1"},
                   format="json")
    assert r.status_code == 400 and "has no customer" in str(r.json())


def test_paid_bill_by_voice(shop, api, bridge, settings):  # noqa: F811
    from ai import operations

    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    assert operations.registry()["messages_send_bill_create"].sends == "message"
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    assert owner.patch("/api/sales/settings/", {"whatsapp_bills": False}, format="json").status_code == 200
    paid = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="9876543210",
                payments=[{"method": "cash", "amount_paise": 11000}]).json()["order"]
    found = [o["operation_id"] for o in tool(owner, "find_operations", query="send the paid bill on whatsapp")["output"]
             ["operations"]]
    assert "messages_send_bill_create" in found
    r = tool(owner, "prepare_operation", operation_id="messages_send_bill_create",
             body={"order": paid["id"], "channel": "whatsapp", "to": "3210"}, summary="Send Rahul his bill on WhatsApp")
    rows = {row["label"]: row["value"] for row in r["actions"][0]["params"]["rows"]}
    assert paid["bill_number"] in rows["Order"] and rows["To"] == "3210"
    done = tool(owner, "confirm_action", action_id=r["actions"][0]["id"])
    assert done["output"]["status"] == "done" and bridge["sent"][-1]["path"] == "/send-file"


def test_a_bill_link_signed_a_second_later_still_matches_its_preview(shop, api, bridge, settings, monkeypatch):  # noqa: F811
    import sales.services

    settings.WHATSAPP = {**settings.WHATSAPP, "ALLOW_ONLY": set()}
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    add_rahul(owner)
    assert owner.patch("/api/sales/settings/", {"whatsapp_bills": False}, format="json").status_code == 200
    paid = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="9876543210",
                payments=[{"method": "cash", "amount_paise": 11000}]).json()["order"]
    p = owner.get("/api/messages/bill-preview/", {"order": paid["id"], "channel": "whatsapp", "to": "1"}).json()
    settings.WEB_URL = "https://app.example.in"  # a public address: links may go in the words
    monkeypatch.setattr(sales.services, "bill_link", lambda order: "https://app.example.in/b/signed-a-second-later")
    sent = owner.post("/api/messages/send-bill/", {"order": paid["id"], "channel": "whatsapp",
                                                   "to": "1", "fingerprint": p["fingerprint"]}, format="json")
    assert sent.status_code == 200 and sent.json()["sent"] is True, sent.json()  # still the previewed message
