"""Till essentials: tokens, order type, B2B GSTIN, who served each line, safe retries; and the range reports."""

import uuid

import pytest
from django.utils import timezone

from core.context import tenant_context
from core.validators import gstin_check_char

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db

UPI = [{"method": "upi", "amount_paise": 11000}]


def test_counter_orders_get_a_daily_token_and_tables_do_not(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    first = bill(cashier, shop, [line(shop, "Masala dosa")], payments=UPI).json()
    second = bill(cashier, shop, [line(shop, "Masala dosa")], payments=UPI, mode="takeaway").json()
    assert (first["order"]["token"], second["order"]["token"]) == (1, 2)
    assert second["receipt"]["token"] == 2 and second["receipt"]["mode_label"] == "Takeaway"
    held = bill(cashier, shop, [line(shop, "Masala dosa")], hold=True).json()["order"]
    assert held["token"] is None
    cashier.post(f"/api/orders/{held['id']}/send-to-kitchen/")
    ticket = cashier.get("/api/kitchen/tickets/").json()[0]
    assert ticket["token"] == 3 and ticket["mode"] == "counter"
    with tenant_context(shop["tenant"].id):
        from resources.models import Resource

        table = Resource.objects.filter(location=shop["location"]).first() or Resource.objects.create(
            location=shop["location"], name="Table 1", kind="table")
    dine = bill(cashier, shop, [line(shop, "Masala dosa")], payments=UPI, mode="dine_in",
                resource=str(table.id)).json()["order"]
    assert dine["token"] is None


def test_a_b2b_bill_checks_the_buyers_gstin_and_a_cafe_charges_cgst_sgst_to_any_state(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    bad = bill(cashier, shop, [line(shop, "Masala dosa")], payments=UPI, buyer_gstin="27ABCDE1234F1Z9")
    assert bad.status_code == 400 and "check digit" in str(bad.json())
    mh = "27ABCDE1234F1Z" + gstin_check_char("27ABCDE1234F1Z")
    r = bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}],
             buyer_gstin=mh.lower(), customer_name="Sharma Traders")
    order = r.json()["order"]
    assert r.status_code == 201 and order["buyer_gstin"] == mh
    # Restaurant service is supplied where it's performed (IGST Act s.12(4)): CGST + SGST even for a Maharashtra buyer.
    assert order["igst_paise"] == 0 and order["cgst_paise"] > 0


def test_other_services_to_a_buyer_in_another_state_charge_igst(shop, monkeypatch):  # noqa: F811
    from sales import services
    from tenancy.models import Location

    mh = "27ABCDE1234F1Z" + gstin_check_char("27ABCDE1234F1Z")
    with tenant_context(shop["tenant"].id):
        here = Location.objects.get()
        assert not services.is_interstate(mh, here)  # a café: where it's served
        monkeypatch.setattr(services, "_template", lambda: "services")  # a consultant: the buyer's state
        assert services.is_interstate(mh, here) and not services.is_interstate("", here)
        assert not services.is_interstate(here.state_code + mh[2:], here)


def test_who_served_each_line_and_the_staff_report(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from tenancy.models import Membership

        manager = Membership.objects.get(user=shop["manager"])
    stranger = {**line(shop, "Masala dosa"), "staff": str(uuid.uuid4())}
    assert bill(cashier, shop, [stranger], payments=UPI).status_code == 400
    served = {**line(shop, "Masala dosa"), "staff": str(manager.id)}
    assert bill(cashier, shop, [served], payments=UPI).status_code == 201
    bill(cashier, shop, [line(shop, "Masala dosa")], payments=UPI)  # no one picked: the cashier gets it
    people = {p["name"]: p for p in owner.get("/api/reports/staff/").json()["report"]["people"]}
    assert people["Manager"]["bills"] == 1 and people["Cashier"]["bills"] == 1
    assert people["Manager"]["sales_paise"] == people["Cashier"]["sales_paise"] > 0


def test_a_double_tap_makes_one_bill(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    key = {"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())}
    body = {"location": str(shop["location"].id), "lines": [line(shop, "Masala dosa")], "payments": UPI}
    one = cashier.post("/api/orders/", body, format="json", **key)
    two = cashier.post("/api/orders/", body, format="json", **key)
    assert one.status_code == two.status_code == 201 and two["Idempotent-Replay"] == "true"
    assert one.json()["order"]["id"] == two.json()["order"]["id"]
    wrong = {**body, "payments": [{"method": "upi", "amount_paise": 100}]}
    fresh = {"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())}
    assert cashier.post("/api/orders/", wrong, format="json", **fresh).status_code == 400
    assert cashier.post("/api/orders/", body, format="json", **fresh).status_code == 201  # a failure isn't remembered
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        assert Order.objects.filter(status="paid").count() == 2


def test_sales_by_day_busy_hours_and_items_that_did_not_sell(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}])
    today = timezone.localdate()
    days = owner.get(f"/api/reports/range/?start={today.replace(day=1)}&end={today}").json()["report"]
    assert days["days"][-1]["bills"] == 1 and days["sales_paise"] == 22000 and days["best_day"]["date"] == str(today)
    assert owner.get("/api/reports/range/?start=2026-12-01&end=2026-01-01").status_code == 400
    hours = owner.get("/api/reports/hours/?days=7").json()["report"]
    assert len(hours["cells"]) == 7 * 24
    unsold = {i["name"] for i in owner.get("/api/reports/unsold/?days=30").json()["report"]["items"]}
    assert "Masala dosa" not in unsold and "Filter coffee" in unsold
