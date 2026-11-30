"""Loyalty: points earned on paid bills, used at the till as a discount, given back when a bill is cancelled."""

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db
PHONE = "98123 45678"


def points(client, customer_id):
    return client.get(f"/api/loyalty/customers/{customer_id}/").json()["points"]


def test_points_are_earned_used_as_a_discount_and_given_back_on_cancel(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    assert owner.put("/api/loyalty/program/", {"is_active": True, "points_per_100": "10", "point_value_paise": 100,
                                               "min_redeem_points": 10, "welcome_points": 20}, format="json").status_code == 200
    dosas = [line(shop, "Masala dosa", 10)]  # ₹1,100 incl. 5% GST: ₹1,047.62 before GST
    first = bill(cashier, shop, dosas, customer_phone=PHONE, customer_name="Ravi",
                 payments=[{"method": "upi", "amount_paise": 110000}]).json()["order"]
    customer = first["customer"]
    assert points(owner, customer) == 104 + 20  # 10 per ₹100 before GST, plus welcome points

    quote = cashier.post("/api/sales/quote/", {"location": str(shop["location"].id), "lines": [line(shop, "Masala dosa")],
                                               "customer_phone": PHONE, "redeem_points": 50}, format="json").json()
    assert quote["loyalty_points"] == 50 and quote["discount_paise"] == 5000 and quote["total_paise"] == 6000
    too_many = cashier.post("/api/sales/quote/", {"location": str(shop["location"].id), "lines": [line(shop, "Masala dosa")],
                                                  "customer_phone": PHONE, "redeem_points": 100}, format="json")
    assert too_many.status_code == 400 and "up to 50%" in str(too_many.json())

    paid = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone=PHONE, redeem_points=50,
                payments=[{"method": "cash", "amount_paise": 6000}]).json()["order"]
    assert paid["discount_reason"] == "Loyalty: 50 points (₹50)" and paid["taxable_paise"] < 6000
    assert points(owner, customer) == 124 - 50 + 5  # used 50, earned 5 on what was paid
    owner.post(f"/api/orders/{paid['id']}/void/", {"reason": "Wrong customer"}, format="json")
    assert points(owner, customer) == 124  # the cancelled bill's points are reversed both ways

    summary = owner.get("/api/loyalty/overview/").json()
    assert summary["members"] == 1 and summary["points_outstanding"] == 124 and summary["liability_paise"] == 12400
    with tenant_context(shop["tenant"].id):
        from ai import tools

        assert tools.run("loyalty_overview", {}, tenant=shop["tenant"])["liability_rupees"] == 124


def test_the_till_can_read_the_rules_but_only_the_owner_changes_them(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    assert cashier.get("/api/loyalty/program/").status_code == 200
    assert cashier.put("/api/loyalty/program/", {"is_active": True}, format="json").status_code == 403
    r = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone=PHONE, redeem_points=10,
             payments=[{"method": "cash", "amount_paise": 11000}])
    assert r.status_code == 400 and "switched off" in str(r.json())
