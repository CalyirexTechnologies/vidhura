"""Buying credits by UPI: the pack's QR, the payment confirmed, credits added once, the cost in Expenses."""

import pytest

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_buying_a_pack_adds_credits_once_and_files_the_expense(shop, api, monkeypatch, settings):  # noqa: F811
    from sales import upi

    settings.CASHFREE = {**settings.CASHFREE, "APP_ID": "test", "SECRET_KEY": "test", "ENV": "sandbox"}
    calls = []

    def fake_call(method, path, body=None, extra=None):
        calls.append((method, path))
        if path == "/orders":
            return {"payment_session_id": "s1"}
        if path == "/orders/sessions":
            return {"cf_payment_id": 77, "data": {"payload": {"qrcode": "data:image/png;base64,AAA"}}}
        if path.endswith("/payments"):
            amount = calls_amount[0]
            return [{"payment_status": "SUCCESS", "payment_amount": amount, "bank_reference": "4455", "cf_payment_id": 77}]
        return {}

    calls_amount = []
    monkeypatch.setattr(upi, "_call", fake_call)
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    packs = owner.get("/api/credits/packs/").json()
    assert packs["can_pay"] is True and packs["packs"][0]["total_paise"] == 49_900 + 8_982
    assert cashier.post("/api/credits/buy/", {"pack": "small"}, format="json").status_code == 403
    before = owner.get("/api/credits/").json()["balance"]
    p = owner.post("/api/credits/buy/", {"pack": "small"}, format="json").json()
    assert p["status"] == "pending" and p["qr"].startswith("data:image/") and p["amount_paise"] == 58_882
    calls_amount.append(588.82)
    done = owner.get(f"/api/credits/purchases/{p['id']}/").json()
    assert done["status"] == "paid" and done["invoice_number"].startswith("VCR/")
    owner.get(f"/api/credits/purchases/{p['id']}/")  # polling again never adds twice
    assert float(owner.get("/api/credits/").json()["balance"]) == float(before) + 500
    with tenant_context(shop["tenant"].id):
        from money.models import Expense

        spend = Expense.objects.get(source="credits")
        assert spend.amount_paise == 58_882 and spend.gst_paise == 8_982 and spend.vendor == "Vidhura"
