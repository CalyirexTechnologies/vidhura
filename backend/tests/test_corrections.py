"""Corrections: taking food off after the kitchen has it, a cashier cancelling their own fresh bill, refund by line."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_taking_food_off_after_the_kitchen_has_it_needs_a_reason(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    dosa = shop["items"]["Masala dosa"]
    held = bill(cashier, shop, [line(shop, "Masala dosa", 2)], hold=True).json()["order"]
    cashier.post(f"/api/orders/{held['id']}/send-to-kitchen/")
    one = {"location": str(shop["location"].id), "order": held["id"], "lines": [line(shop, "Masala dosa", 1)], "hold": True}
    r = cashier.post("/api/orders/", one, format="json")
    assert r.status_code == 400 and "already went to the kitchen" in str(r.json())
    r = cashier.post("/api/orders/", {**one, "cancellations": [{"item": str(dosa.id), "reason": "out_of_stock"}]},
                     format="json")
    assert r.status_code == 201, r.json()
    cancelled = r.json()["order"]["cancellations"][0]
    assert cancelled["qty"] == 1 and cancelled["reason"] == "out_of_stock" and cancelled["sent"] is False
    with tenant_context(shop["tenant"].id):
        dosa.refresh_from_db()
        assert dosa.sold_out_on == timezone.localdate()  # out of stock marks it sold out
    assert cashier.post("/api/orders/", one, format="json").status_code == 201  # the reason is already on the bill
    cashier.post(f"/api/orders/{held['id']}/send-to-kitchen/")
    tickets = cashier.get("/api/kitchen/tickets/").json()
    cancel_row = next(r for t in tickets for r in t["lines"] if r["qty"] < 0)
    assert cancel_row["qty"] == -1 and cancel_row["cancel_reason"] == "Out of stock"
    owner = api(shop["owner"], shop["tenant"])
    check = owner.get("/api/reports/money/").json()["report"]["cancelled_after_kitchen"]
    assert check[0]["item"] == "Masala dosa" and check[0]["reason"] == "out_of_stock"


def test_a_cashier_can_cancel_their_own_bill_only_just_after_paying(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    fresh = bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}]).json()
    old = bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}]).json()
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        Order.objects.filter(id=old["order"]["id"]).update(paid_at=timezone.now() - timedelta(minutes=6))
    assert cashier.post(f"/api/orders/{fresh['order']['id']}/void/", {"reason": "Wrong item"},
                        format="json").status_code == 200
    late = cashier.post(f"/api/orders/{old['order']['id']}/void/", {"reason": "Wrong item"}, format="json")
    assert late.status_code == 403 and "within 5 minutes" in late.json()["detail"]


def test_refund_by_line_puts_stock_back(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    soap = owner.post("/api/inventory/items/ready-to-sell/", {"items": [str(shop["items"]["Chocolate brownie"].id)]},
                      format="json").json()[0]
    paid = bill(owner, shop, [line(shop, "Chocolate brownie", 3), line(shop, "Filter coffee")],
                payments=[{"method": "upi", "amount_paise": 40000}]).json()["order"]
    brownie_line = next(li for li in paid["lines"] if li["name"] == "Chocolate brownie")
    level = lambda: next(r for r in owner.get("/api/inventory/items/levels/").json() if r["id"] == soap["id"])["unrecorded"]  # noqa: E731
    assert level() == 3
    r = owner.post(f"/api/orders/{paid['id']}/refund/", {"method": "upi", "reason": "Stale", "restock": True,
                                                         "lines": [{"line": brownie_line["id"], "qty": "2"}]}, format="json")
    assert r.status_code == 201, r.json()
    refund = r.json()
    assert refund["status"] == "approved" and refund["amount_paise"] == brownie_line["total_paise"] * 2 // 3
    assert refund["lines"][0]["qty"] == 2 and level() == 1
    too_many = owner.post(f"/api/orders/{paid['id']}/refund/", {"method": "upi", "reason": "x",
                                                                "lines": [{"line": brownie_line["id"], "qty": "2"}]},
                          format="json")
    assert too_many.status_code == 400 and "Only 1" in str(too_many.json())
