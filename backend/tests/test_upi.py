"""UPI that confirms itself: a QR for the exact amount, paid, then attached to the bill once."""

import pytest

from .test_sales import line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def cashfree(settings, monkeypatch):
    from sales import upi

    settings.CASHFREE = {"APP_ID": "test", "SECRET_KEY": "test", "ENV": "sandbox"}
    state = {"paid": False, "amount": 0}

    def fake(method, path, body=None, extra=None):
        if path == "/orders":
            state["amount"] = body["order_amount"]
            return {"payment_session_id": "sess_1", "order_status": "ACTIVE"}
        if path == "/orders/sessions":
            return {"cf_payment_id": 555, "data": {"payload": {"qrcode": "data:image/png;base64,iVBOR"}}}
        if path == "/simulate":
            state["paid"] = True
            return {"simulation_id": "sim_1"}
        if path.endswith("/payments"):
            return [{"payment_status": "SUCCESS" if state["paid"] else "NOT_ATTEMPTED", "cf_payment_id": 555,
                     "payment_amount": state["amount"], "bank_reference": "411234567890"}]
        return {}

    monkeypatch.setattr(upi, "_call", fake)
    return state


def test_a_bill_paid_by_the_upi_qr_confirms_itself_and_counts_once(shop, api, cashfree):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    assert cashier.get("/api/payments/upi/config/").json() == {"available": True, "sandbox": True}
    qr = cashier.post("/api/payments/upi/", {"location": str(shop["location"].id), "amount_paise": 11000},
                      format="json").json()
    assert qr["status"] == "pending" and qr["qr"].startswith("data:image/png")
    assert cashier.get(f"/api/payments/upi/{qr['id']}/").json()["status"] == "pending"
    body = {"location": str(shop["location"].id), "lines": [line(shop, "Masala dosa")],
            "payments": [{"method": "upi", "amount_paise": 11000, "online_payment": qr["id"]}]}
    assert cashier.post("/api/orders/", body, format="json").status_code == 400  # not paid yet
    paid = cashier.post(f"/api/payments/upi/{qr['id']}/simulate/").json()
    assert paid["status"] == "paid" and paid["bank_reference"] == "411234567890"
    r = cashier.post("/api/orders/", body, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["order"]["payments"][0]["reference"] == "UPI 411234567890"
    again = cashier.post("/api/orders/", body, format="json")
    assert again.status_code == 400  # the same payment can't pay two bills
    wrong = {**body, "lines": [line(shop, "Masala dosa", 2)],
             "payments": [{"method": "upi", "amount_paise": 22000, "online_payment": qr["id"]}]}
    assert cashier.post("/api/orders/", wrong, format="json").status_code == 400
