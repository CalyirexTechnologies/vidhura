"""Email: bills by email (from the counter or later), the table's menu code that signs people up, offer emails to
people who said yes, and one-tap unsubscribe. Without Gmail set up, emails are kept as previews."""

import pytest
from django.core import mail

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def gmail(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "cafe@example.com", "app-password"


def test_bills_go_by_email_and_stay_as_previews_until_email_is_set_up(shop, api, settings):  # noqa: F811
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "", ""
    cashier = api(shop["cashier"], shop["tenant"])
    paid = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98450 22222", customer_name="Kavya",
                customer_email="kavya@example.com", payments=[{"method": "upi", "amount_paise": 11000}]).json()["order"]
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer
        from messaging.models import CustomerMessage

        # In Kavya's message log, held (never "sent") because email isn't set up, with the bill attached.
        held = CustomerMessage.objects.get(to="kavya@example.com", channel="email")
        assert held.status == "held" and "SMTP" in held.error and paid["bill_number"] in held.body
        assert held.attachments[0]["order"] == paid["id"]
        assert Customer.objects.get(name="Kavya").email == "kavya@example.com"
    again = cashier.post(f"/api/orders/{paid['id']}/email-bill/", {"email": "kavya@example.com"}, format="json")
    assert again.json()["sent"] is False and again.json()["status"] == "held"
    r = cashier.post(f"/api/orders/{paid['id']}/email-bill/", {"email": "not-an-email"}, format="json")
    assert r.status_code == 400


def test_bill_email_is_really_sent_once_gmail_is_set_up(shop, api, gmail):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    paid = bill(cashier, shop, [line(shop, "Filter coffee", 2)], payments=[{"method": "cash", "amount_paise": 8000}])
    order = paid.json()["order"]
    r = cashier.post(f"/api/orders/{order['id']}/email-bill/", {"email": "Guest@Example.com"}, format="json").json()
    assert r == {"sent": True, "channel": "email", "email": "guest@example.com"}
    assert len(mail.outbox) == 1 and "Chai Point" in mail.outbox[0].subject
    assert mail.outbox[0].from_email.endswith("<cafe@example.com>") and "Total: ₹80" in mail.outbox[0].body
    assert "http" not in mail.outbox[0].body  # no LAN or dev link; the bill is in the mail itself
    html = mail.outbox[0].alternatives[0][0]
    assert "Filter coffee" in html and "CGST" in html and "₹80" in html and "/b/" not in html


def test_scan_the_table_code_sign_up_get_offer_emails_and_unsubscribe(shop, api, client, gmail):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    links = owner.get("/api/marketing/menu-links/").json()
    table = next(link for link in links if link["kind"] == "table")
    token = table["url"].split("/m/")[1]
    menu = client.get(f"/api/public/menu/{token}/").json()
    assert menu["business"] == "Chai Point" and menu["table"] == table["name"]
    assert any(i["name"] == "Masala dosa" for c in menu["categories"] for i in c["items"])
    assert client.get(f"/api/public/menu/{token[:-4]}AAAA/").status_code == 400
    joined = client.post(f"/api/public/menu/{token}/", {"email": "Riya@Example.com", "name": "Riya Sen",
                                                        "opted_in": True}, content_type="application/json", HTTP_X_APP_CSRF="1")
    assert joined.status_code == 201
    client.post(f"/api/public/menu/{token}/", {"email": "no@example.com", "opted_in": False},
                content_type="application/json", HTTP_X_APP_CSRF="1")
    contacts = owner.get("/api/marketing/contacts/").json()
    assert contacts["total"] == 2 and contacts["subscribed"] == 1 and contacts["from_table_scan"] == 1
    assert next(a for a in contacts["audiences"] if a["key"] == "table_scan")["count"] == 1

    offer = owner.post("/api/marketing/offers/", {"code": "MENU10", "name": "Menu", "kind": "percent", "value": 10},
                       format="json").json()
    campaign = owner.post("/api/marketing/campaigns/", {"name": "Weekend", "channel": "email", "audience": "table_scan",
                                                        "subject": "{name}, a weekend treat", "offer": offer["id"],
                                                        "message": "Hi {name}, 10% off this weekend."},
                          format="json").json()
    assert campaign["channel"] == "email" and campaign["audience_size"] == 1
    queued = owner.post(f"/api/marketing/campaigns/{campaign['id']}/send/").json()
    assert queued["status"] == "sending"  # approved; the emails go out within the daily limit
    with tenant_context(shop["tenant"].id):
        from marketing.emailing import process_queue

        process_queue(sleep=False)
    sent = owner.get(f"/api/marketing/campaigns/{campaign['id']}/").json()
    assert sent["sent_count"] == 1 and sent["status"] == "sent" and sent["results"]["cost_paise"] == 0
    msg = mail.outbox[-1]
    assert msg.to == ["riya@example.com"] and msg.subject == "Riya, a weekend treat" and "MENU10" in msg.alternatives[0][0]
    unsub = msg.extra_headers["List-Unsubscribe"].strip("<>").split("/u/")[1]
    assert client.get(f"/api/public/unsubscribe/{unsub}/").json()["unsubscribed"] is False
    assert client.post(f"/api/public/unsubscribe/{unsub}/", HTTP_X_APP_CSRF="1").json()["unsubscribed"] is True
    assert owner.get("/api/marketing/contacts/").json()["subscribed"] == 0  # never emailed offers again
