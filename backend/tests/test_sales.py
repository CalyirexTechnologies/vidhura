"""Billing: GST maths, checkout, manager-PIN discounts, udhaar, voids, refunds, the drawer, offers and reports."""

from decimal import Decimal

import pytest
from django.contrib.auth.hashers import make_password

from core.context import tenant_context
from core.validators import gstin_check_char
from sales import gst

pytestmark = pytest.mark.django_db


# ---- pure GST maths --------------------------------------------------------------------------------------------------

def test_gst_inclusive_exclusive_and_split():
    lines = [gst.Line(11000, Decimal(1), 500, True), gst.Line(10000, Decimal(2), 1800, False)]
    t = gst.compute(lines, round_to_rupee=False)
    assert (lines[0].taxable_paise, lines[0].tax_paise, lines[0].total_paise) == (10476, 524, 11000)
    assert (lines[1].taxable_paise, lines[1].tax_paise, lines[1].total_paise) == (20000, 3600, 23600)
    assert t.cgst_paise + t.sgst_paise == 4124 and t.igst_paise == 0
    assert t.total_paise == 34600


def test_gst_discount_spread_round_off_interstate_and_unregistered():
    lines = [gst.Line(9999, Decimal(1), 500, True), gst.Line(5001, Decimal(1), 500, True)]
    t = gst.compute(lines, discount_paise=1000)
    assert [line.discount_paise for line in lines] == [667, 333]
    assert t.total_paise - t.round_off_paise == 14000 and t.total_paise % 100 == 0
    inter = gst.compute([gst.Line(10000, Decimal(1), 1800, False)], interstate=True, round_to_rupee=False)
    assert (inter.igst_paise, inter.cgst_paise, inter.total_paise) == (1800, 0, 11800)
    none = gst.compute([gst.Line(10000, Decimal(1), 1800, False)], charges_gst=False)
    assert (none.total_paise, none.cgst_paise) == (10000, 0)


def test_amount_in_words():
    assert gst.amount_in_words(12345650) == (
        "Rupees One Lakh Twenty Three Thousand Four Hundred Fifty Six and Fifty Paise Only")
    assert gst.amount_in_words(4000) == "Rupees Forty Only"


# ---- the billing flow ------------------------------------------------------------------------------------------------

@pytest.fixture
def shop(make_user, make_business, add_member):
    owner, cashier, manager = make_user("Owner"), make_user("Cashier"), make_user("Manager")
    tenant = make_business(owner, "cafe", "Chai Point")
    add_member(tenant, cashier, "cashier")
    manager_member = add_member(tenant, manager, "location_manager")
    with tenant_context(tenant.id):
        from catalog.models import Item
        from tenancy.models import Location

        location = Location.objects.get()
        location.gstin = "29ABCDE1234F1Z" + gstin_check_char("29ABCDE1234F1Z")
        location.save()
        manager_member.pin_hash = make_password("2468")
        manager_member.save()
        items = {i.name: i for i in Item.objects.all()}
    return {"tenant": tenant, "owner": owner, "cashier": cashier, "manager": manager, "manager_member": manager_member,
            "location": location, "items": items}


def line(shop, name, qty=1):
    return {"item": str(shop["items"][name].id), "qty": qty}


def bill(client, shop, lines, **extra):
    return client.post("/api/orders/", {"location": str(shop["location"].id), "lines": lines, **extra}, format="json")


def test_checkout_prices_on_the_server_numbers_bills_and_gives_change(shop, api):
    cashier = api(shop["cashier"], shop["tenant"])
    cart = [line(shop, "Masala dosa", 2), line(shop, "Filter coffee")]
    quote = cashier.post("/api/sales/quote/", {"location": str(shop["location"].id), "lines": cart}, format="json")
    assert quote.status_code == 200 and quote.json()["total_paise"] == 26000

    r = bill(cashier, shop, cart, payments=[{"method": "cash", "amount_paise": 26000, "tendered_paise": 30000}])
    assert r.status_code == 201, r.json()
    order, receipt = r.json()["order"], r.json()["receipt"]
    assert order["status"] == "paid" and order["bill_number"].startswith("MAIN/") and order["bill_number"].endswith("/00001")
    assert order["cgst_paise"] == order["sgst_paise"] > 0
    assert receipt["title"] == "Tax Invoice" and receipt["payments"][0]["change_paise"] == 4000
    assert receipt["amount_in_words"] == "Rupees Two Hundred Sixty Only"

    second = bill(cashier, shop, [line(shop, "Veg puff")], payments=[{"method": "upi", "amount_paise": 4500}])
    assert second.json()["order"]["bill_number"].endswith("/00002")
    short = bill(cashier, shop, [line(shop, "Veg puff")], payments=[{"method": "cash", "amount_paise": 100}])
    assert short.status_code == 400


def test_udhaar_needs_a_customer_and_builds_their_profile(shop, api):
    from customers.models import Customer

    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    cart = [line(shop, "Masala dosa")]
    assert bill(cashier, shop, cart, payments=[{"method": "udhaar", "amount_paise": 11000}]).status_code == 400
    r = bill(cashier, shop, cart, customer_phone="98123 45678", customer_name="Ravi",
             payments=[{"method": "udhaar", "amount_paise": 11000}])
    assert r.status_code == 201
    with tenant_context(shop["tenant"].id):
        customer = Customer.objects.get()
        assert (customer.visits, customer.spend_paise, customer.khata_balance_paise) == (1, 11000, 11000)
    paid = owner.post(f"/api/customers/{customer.id}/collect/", {"amount_paise": 20000, "method": "cash"}, format="json")
    assert paid.status_code == 200 and paid.json()["udhaar_paise"] == 0  # never collects more than is owed


def test_big_discount_needs_a_manager_pin(shop, api):
    cashier = api(shop["cashier"], shop["tenant"])
    cart = [line(shop, "Masala dosa", 4)]  # ₹440
    body = {"discount": {"kind": "percent", "value": "25", "reason": "Regular"},
            "payments": [{"method": "cash", "amount_paise": 33000}]}
    r = bill(cashier, shop, cart, **body)
    assert r.status_code == 400 and r.json()["code"] == "discount_needs_approval"
    wrong = bill(cashier, shop, cart, approval={"member_id": str(shop["manager_member"].id), "pin": "1111"}, **body)
    assert wrong.status_code == 403
    ok = bill(cashier, shop, cart, approval={"member_id": str(shop["manager_member"].id), "pin": "2468"}, **body)
    assert ok.status_code == 201 and ok.json()["order"]["discount_paise"] == 11000
    small = bill(cashier, shop, cart, discount={"kind": "flat", "value": "2000"},
                 payments=[{"method": "cash", "amount_paise": 42000}])
    assert small.status_code == 201  # within the 10% cap


def test_voids_and_refunds_need_a_manager_and_issue_credit_notes(shop, api):
    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    oid = bill(cashier, shop, [line(shop, "Masala dosa")],
               payments=[{"method": "card", "amount_paise": 11000}]).json()["order"]["id"]
    with tenant_context(shop["tenant"].id):  # past the cashier's few minutes to cancel their own bill
        from datetime import timedelta

        from django.utils import timezone

        from sales.models import Order

        Order.objects.filter(id=oid).update(paid_at=timezone.now() - timedelta(minutes=10))
    assert cashier.post(f"/api/orders/{oid}/void/", {"reason": "Wrong item"}, format="json").status_code == 403
    requested = cashier.post(f"/api/orders/{oid}/refund/", {"amount_paise": 5000, "method": "card",
                                                            "reason": "Cold food"}, format="json").json()
    assert requested["status"] == "requested" and requested["credit_note_number"] == ""
    approved = owner.post(f"/api/refunds/{requested['id']}/approve/").json()
    assert approved["status"] == "approved" and approved["credit_note_number"].startswith("CNMAI/")
    too_much = owner.post(f"/api/orders/{oid}/refund/", {"amount_paise": 7000, "method": "card", "reason": "x"},
                          format="json")
    assert too_much.status_code == 400
    voided = owner.post(f"/api/orders/{oid}/void/", {"reason": "Customer complaint"}, format="json")
    assert voided.json()["status"] == "void"


def test_cash_drawer_expected_against_counted(shop, api):
    cashier = api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}])
    current = cashier.get(f"/api/drawer/current/?location={shop['location'].id}").json()
    assert current["figures"]["cash_sales_paise"] == 4000  # the drawer opened itself on the first cash sale
    closed = cashier.post(f"/api/drawer/{current['id']}/close/", {"counted_paise": 3900}, format="json").json()
    assert (closed["status"], closed["expected_paise"], closed["counted_paise"]) == ("closed", 4000, 3900)


def test_paying_sends_the_table_to_cleaning(shop, api):
    from resources.models import Resource
    from tasks.models import Task

    cashier = api(shop["cashier"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        table = Resource.objects.filter(kind="table").first()
    cashier.post(f"/api/resources/{table.id}/transition/", {"to": "in_use"}, format="json")
    bill(cashier, shop, [line(shop, "Masala dosa")], resource=str(table.id),
         payments=[{"method": "upi", "amount_paise": 11000}])
    with tenant_context(shop["tenant"].id):
        table.refresh_from_db()
        assert table.status == "needs_cleaning"
        assert Task.objects.filter(kind="cleanup", resource=table, status="open").exists()


def test_held_bills_sold_out_items_and_offer_codes(shop, api):
    from marketing.models import Offer

    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    held = bill(cashier, shop, [line(shop, "Masala dosa")], hold=True).json()["order"]
    assert held["status"] == "open" and held["bill_number"] == ""
    paid = bill(cashier, shop, [line(shop, "Masala dosa", 2)], order=held["id"],
                payments=[{"method": "upi", "amount_paise": 22000}]).json()["order"]
    assert paid["id"] == held["id"] and paid["status"] == "paid"

    owner.post(f"/api/catalog/items/{shop['items']['Veg puff'].id}/sold-out/", {"sold_out": True}, format="json")
    assert bill(cashier, shop, [line(shop, "Veg puff")], payments=[{"method": "upi", "amount_paise": 4500}]).status_code == 400

    with tenant_context(shop["tenant"].id):
        Offer.objects.create(code="WELCOME10", name="Welcome", value=10)
    r = bill(cashier, shop, [line(shop, "Masala dosa")], offer_code="welcome10",
             payments=[{"method": "cash", "amount_paise": 9900}])
    assert r.status_code == 201 and r.json()["order"]["discount_paise"] == 1100
    with tenant_context(shop["tenant"].id):
        assert Offer.objects.get().uses == 1


def test_reports_and_who_sees_costs(shop, api):
    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    for _ in range(2):
        bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}])
    day = owner.get("/api/reports/day/").json()["report"]
    assert day["bills"] == 2 and day["sales_paise"] == 22000 and day["by_method"] == {"upi": 22000}
    items = owner.get("/api/reports/items/").json()["report"]["items"]
    assert items[0]["name"] == "Masala dosa" and items[0]["class"] in {"star", "plowhorse", "puzzle", "dog"}
    assert cashier.get("/api/reports/day/").status_code == 403

    assert all(i["cost_paise"] is None for i in cashier.get("/api/catalog/items/").json())
    assert any(i["cost_paise"] for i in owner.get("/api/catalog/items/").json())
    dosa = shop["items"]["Masala dosa"]
    assert cashier.patch(f"/api/catalog/items/{dosa.id}/", {"price_paise": 12000}, format="json").status_code == 403
    assert owner.patch(f"/api/catalog/items/{dosa.id}/", {"price_paise": 12000}, format="json").status_code == 200
    with tenant_context(shop["tenant"].id):
        from catalog.models import PriceChange

        change = PriceChange.objects.get(item=dosa)
        assert (change.old_paise, change.new_paise) == (11000, 12000)


def test_duplicate_category_names_and_barcodes_are_friendly_errors(shop, api):
    owner = api(shop["owner"], shop["tenant"])
    assert owner.post("/api/catalog/categories/", {"name": "food"}, format="json").status_code == 400
    dosa, puff = shop["items"]["Masala dosa"], shop["items"]["Veg puff"]
    assert owner.patch(f"/api/catalog/items/{dosa.id}/", {"barcode": "8901234567890"}, format="json").status_code == 200
    clash = owner.patch(f"/api/catalog/items/{puff.id}/", {"barcode": "8901234567890"}, format="json")
    assert clash.status_code == 400 and "barcode" in clash.json()
