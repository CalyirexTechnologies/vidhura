"""The bill on the customer's WhatsApp: a link from the till now, sent from the business's number once it is live."""

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_a_paid_bill_goes_to_whatsapp_as_a_link_and_opens_without_login(shop, api, client):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    held = bill(cashier, shop, [line(shop, "Masala dosa")], hold=True).json()["order"]
    assert cashier.post(f"/api/orders/{held['id']}/send-bill/", {"phone": "98450 12345"},
                        format="json").status_code == 400  # not paid yet
    paid = bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}],
                customer_name="Asha").json()["order"]
    assert cashier.post(f"/api/orders/{paid['id']}/send-bill/", {}, format="json").status_code == 400  # no number
    r = cashier.post(f"/api/orders/{paid['id']}/send-bill/", {"phone": "98450 12345"}, format="json").json()
    assert r["sent"] is False and r["channel"] == "link"  # WhatsApp isn't set up in tests: the till sends it
    assert r["wa_url"].startswith("https://wa.me/919845012345?text=%2AChai%20Point%2A") and "/b/" in r["bill_url"]
    assert "Asha" in r["message"] and "http" not in r["message"]  # no LAN or dev link in the words
    token = r["bill_url"].split("/b/")[1]
    page = client.get(f"/api/public/bills/{token}/").json()
    assert page["business"] == "Chai Point" and page["receipt"]["bill_number"] == paid["bill_number"]
    assert page["rate_path"] == f"/r/{token}" and "98450" not in str(page["receipt"])  # number masked
    assert client.get(f"/api/public/bills/{token[:-4]}AAAA/").status_code == 400  # tampered
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        assert Order.objects.get(id=paid["id"]).customer.phone.endswith("9845012345")  # now a customer


def test_bills_go_on_their_own_once_whatsapp_is_live(shop, api, settings, monkeypatch):  # noqa: F811
    from messaging import providers

    sent = []
    monkeypatch.setattr(providers.Msg91, "whatsapp_template",
                        lambda self, phone, template, params, language="en": sent.append((phone, template, params)))
    settings.MESSAGING = {**settings.MESSAGING, "MODE": "msg91", "CHANNELS": ["whatsapp"], "MSG91_AUTH_KEY": "test-key",
                          "MSG91_WA_NUMBER": "919000000000", "MSG91_WA_BILL_TEMPLATE": "vidhura_bill"}
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    assert owner.get("/api/sales/settings/").json()["whatsapp_ready"] is True
    bill(cashier, shop, [line(shop, "Filter coffee")], customer_phone="98450 99999", customer_name="Ravi Kumar",
         payments=[{"method": "cash", "amount_paise": 4000}])
    assert sent and sent[0][1] == "vidhura_bill" and sent[0][2][0] == "Ravi" and sent[0][2][1] == "Chai Point"
    assert owner.patch("/api/sales/settings/", {"whatsapp_bills": False}, format="json").status_code == 200
    bill(cashier, shop, [line(shop, "Filter coffee")], customer_phone="98450 99999",
         payments=[{"method": "cash", "amount_paise": 4000}])
    assert len(sent) == 1  # switched off: nothing more goes out
