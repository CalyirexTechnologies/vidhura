"""Bills for an amount ("a bill for ABC Company for ₹5,000"), changed while held (amount, GST, lines, buyer), then paid
through the same checkout as the Sell screen; and the reads for pending bills, a bill's details and the last
transactions."""

import pytest

from core.context import tenant_context
from core.validators import gstin_check_char

from .test_sales import bill, line, shop  # noqa: F401
from .test_upi import cashfree  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db

SELLER_29 = "29ABCDE1234F1Z" + gstin_check_char("29ABCDE1234F1Z")
BUYER_27 = "27AAACA1234A1Z" + gstin_check_char("27AAACA1234A1Z")  # Maharashtra: still CGST + SGST for a café (s.12(4))


def amount_bill(client, shop, **body):  # noqa: F811
    return client.post("/api/orders/amount/", {"location": str(shop["location"].id), **body}, format="json")


def change(client, order_id, **body):
    return client.patch(f"/api/orders/{order_id}/", body, format="json")


def registered(tenant):
    """Give the business's outlet a GSTIN, so its bills carry GST."""
    from tenancy.models import Location

    with tenant_context(tenant.id):
        location = Location.objects.get()
        location.gstin = SELLER_29
        location.save()
        return location


def test_an_amount_bill_for_a_company_is_changed_then_paid_in_cash(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    r = amount_bill(owner, shop, amount_paise=500000, description="Catering advance", buyer_name="ABC Company",
                    buyer_gstin=BUYER_27.lower())
    assert r.status_code == 201, r.json()
    order, receipt = r.json()["order"], r.json()["receipt"]
    assert order["status"] == "open" and order["bill_number"] == ""  # held: numbered only when paid
    assert order["customer_name"] == "ABC Company" and order["buyer_gstin"] == BUYER_27
    only = order["lines"][0]
    assert (only["name"], only["hsn_code"], only["tax_bp"], only["tax_inclusive"]) == ("Catering advance", "996331",
                                                                                         500, True)
    # A café's usual: 5% included. ₹5,000 is the total; the GST is carved out of it. Restaurant service is supplied
    # where it's performed, so a buyer registered in Maharashtra still pays CGST + SGST, not IGST.
    assert (order["total_paise"], order["igst_paise"], order["taxable_paise"]) == (500000, 0, 476190)
    assert order["cgst_paise"] + order["sgst_paise"] == 23810
    assert receipt["title"] == "Tax Invoice" and receipt["buyer_gstin"] == BUYER_27

    def now(**body):
        out = change(owner, order["id"], **body)
        assert out.status_code == 200, out.json()
        return out.json()["order"]

    assert now(amount_paise=1200000)["total_paise"] == 1200000                    # "make it ₹12,000"
    added = now(gst="add")                                                         # "add GST": on top
    assert (added["taxable_paise"], added["cgst_paise"] + added["sgst_paise"], added["total_paise"]) == (1200000, 60000,
                                                                                                    1260000)
    assert added["lines"][0]["tax_inclusive"] is False and added["lines"][0]["name"] == "Catering advance"
    assert now(tax_bp=1800)["total_paise"] == 1416000                              # at 18%
    same_state = now(buyer_gstin="", buyer_name="ABC Company Pvt Ltd")             # the buyer changes
    assert (same_state["igst_paise"], same_state["cgst_paise"] + same_state["sgst_paise"]) == (0, 216000)
    assert same_state["customer_name"] == "ABC Company Pvt Ltd" and same_state["buyer_gstin"] == ""
    assert now(gst="none")["total_paise"] == 1200000                               # "without GST"
    assert now(gst="add")["total_paise"] == 1416000                                # the 18% was kept

    # The Sell screen sends the amount line back as just the item and its price: the quote and the re-hold keep its
    # description and GST (the held bill is the record of them).
    custom = now(note="Advance for 30 Nov")["lines"][0]
    screen = {"location": str(shop["location"].id), "order": order["id"],
              "lines": [{"item": custom["item"], "qty": "1", "unit_price_paise": 1200000}]}
    quote = owner.post("/api/sales/quote/", screen, format="json")
    assert quote.status_code == 200 and quote.json()["total_paise"] == 1416000
    assert quote.json()["lines"][0]["name"] == "Catering advance"
    rehold = owner.post("/api/orders/", {**screen, "hold": True, "customer_name": "ABC Company Pvt Ltd"},
                        format="json")
    assert rehold.status_code == 201 and rehold.json()["order"]["total_paise"] == 1416000
    assert rehold.json()["order"]["lines"][0]["name"] == "Catering advance"

    paid = owner.post(f"/api/orders/{order['id']}/pay/", {"method": "cash", "tendered_paise": 1500000},
                      format="json")
    assert paid.status_code == 200, paid.json()
    bill_out, receipt = paid.json()["order"], paid.json()["receipt"]
    assert bill_out["status"] == "paid" and bill_out["bill_number"].startswith("MAIN/")
    assert [(p["method"], p["amount_paise"]) for p in bill_out["payments"]] == [("cash", 1416000)]
    assert receipt["payments"][0]["change_paise"] == 84000
    assert receipt["lines"][0]["name"] == "Catering advance" and receipt["lines"][0]["tax_pct"] == 18
    assert receipt["title"] == "Tax Invoice" and receipt["customer"]["name"] == "ABC Company Pvt Ltd"
    # Paid is final: no second payment, no more changes.
    assert owner.post(f"/api/orders/{order['id']}/pay/", {"method": "cash"}, format="json").status_code == 400
    assert "already paid" in change(owner, order["id"], amount_paise=100).json()["detail"]
    with tenant_context(shop["tenant"].id):
        from sales.models import Payment

        assert Payment.objects.filter(order_id=order["id"]).count() == 1


def test_an_amount_bill_paid_by_its_upi_qr(shop, api, cashfree):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    order = amount_bill(owner, shop, amount_paise=250000, buyer_name="ABC Company").json()["order"]
    qr = owner.post("/api/payments/upi/", {"location": str(shop["location"].id),
                                           "amount_paise": order["total_paise"]}, format="json").json()
    early = owner.post(f"/api/orders/{order['id']}/pay/", {"online_payment": qr["id"]}, format="json")
    assert early.status_code == 400  # not paid yet
    assert owner.post(f"/api/payments/upi/{qr['id']}/simulate/").json()["status"] == "paid"
    paid = owner.post(f"/api/orders/{order['id']}/pay/", {"online_payment": qr["id"]}, format="json")
    assert paid.status_code == 200, paid.json()
    payment = paid.json()["order"]["payments"][0]
    assert payment["method"] == "upi" and payment["reference"] == "UPI 411234567890"

    rows = owner.get("/api/sales/transactions/").json()
    assert rows[0]["kind"] == "payment" and rows[0]["method"] == "upi" and rows[0]["status"] == "paid"
    assert rows[0]["upi"] == "paid, bank ref 411234567890" and rows[0]["bill_number"] == paid.json()["order"]["bill_number"]
    assert rows[0]["amount_paise"] == 250000 and rows[0]["customer_name"] == "ABC Company" and rows[0]["time"]


def test_a_free_amount_through_the_checkout_api(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    lines = [{"unit_price_paise": 100000, "description": "Hall booking", "gst": "add"}, line(shop, "Masala dosa")]
    r = bill(cashier, shop, lines, payments=[{"method": "cash", "amount_paise": 116000}])
    assert r.status_code == 201, r.json()
    hall, dosa = r.json()["order"]["lines"]
    assert (hall["name"], hall["taxable_paise"], hall["tax_paise"], hall["total_paise"]) == ("Hall booking", 100000,
                                                                                             5000, 105000)
    assert dosa["name"] == "Masala dosa" and dosa["total_paise"] == 11000
    # One custom amount item per business, made once, reused.
    again = bill(cashier, shop, [{"unit_price_paise": 5000}], payments=[{"method": "cash", "amount_paise": 5000}])
    assert again.json()["order"]["lines"][0]["item"] == hall["item"]
    assert again.json()["order"]["lines"][0]["name"] == "Custom amount"
    with tenant_context(shop["tenant"].id):
        from catalog.models import Item

        assert Item.objects.filter(code="AMOUNT").count() == 1
    # A menu item's price and GST stay the menu's; a line needs an item or an amount.
    menu_gst = bill(cashier, shop, [{**line(shop, "Masala dosa"), "gst": "add"}], hold=True)
    assert menu_gst.status_code == 400 and "set on the menu" in str(menu_gst.json())
    assert bill(cashier, shop, [{"qty": 1}], hold=True).status_code == 400


def test_a_shop_says_the_rate_and_an_unregistered_business_adds_no_gst(make_user, make_business, api):
    kirana_owner = make_user("Kirana owner")
    kirana = make_business(kirana_owner, "retail", "Sri Lakshmi Stores")
    location = registered(kirana)
    owner = api(kirana_owner, kirana)
    body = {"location": str(location.id), "amount_paise": 112000, "buyer_name": "Hotel Annapoorna"}
    asked = owner.post("/api/orders/amount/", body, format="json")
    assert asked.status_code == 400 and "GST rate" in str(asked.json()["tax_bp"])
    ok = owner.post("/api/orders/amount/", {**body, "tax_bp": 1200}, format="json")
    assert ok.status_code == 201, ok.json()
    assert ok.json()["order"]["lines"][0]["tax_bp"] == 1200 and ok.json()["order"]["total_paise"] == 112000
    exempt = owner.post("/api/orders/amount/", {**body, "gst": "none"}, format="json")
    assert exempt.status_code == 201 and exempt.json()["order"]["cgst_paise"] == 0

    cafe_owner = make_user("Cart owner")
    cart = make_business(cafe_owner, "cafe", "Tea Cart")  # no GSTIN: it charges no GST
    with tenant_context(cart.id):
        from tenancy.models import Location

        cart_location = Location.objects.get()
    client = api(cafe_owner, cart)
    refused = client.post("/api/orders/amount/", {"location": str(cart_location.id), "amount_paise": 50000,
                                                  "gst": "add"}, format="json")
    assert refused.status_code == 400 and "can't be added" in refused.json()["gst"]
    plain = client.post("/api/orders/amount/", {"location": str(cart_location.id), "amount_paise": 50000},
                        format="json")
    assert plain.status_code == 201 and plain.json()["receipt"]["title"] == "Bill"
    assert plain.json()["order"]["total_paise"] == 50000 and plain.json()["order"]["cgst_paise"] == 0


@pytest.mark.parametrize("template, rate, sac", [("salon", 500, "999721"), ("gym", 500, "999723"),
                                                 ("cafe", 500, "996331"), ("bakery", 500, "996331")])
def test_the_usual_gst_for_each_kind_of_business(make_user, make_business, api, template, rate, sac):
    person = make_user("Owner")
    tenant = make_business(person, template)
    location = registered(tenant)
    r = api(person, tenant).post("/api/orders/amount/", {"location": str(location.id), "amount_paise": 100000,
                                                         "gst": "add"}, format="json")
    assert r.status_code == 201, r.json()
    li = r.json()["order"]["lines"][0]
    assert (li["tax_bp"], li["hsn_code"], li["total_paise"]) == (rate, sac, 100000 + rate * 10)


def test_lines_on_a_held_bill_change_come_off_and_go_on(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    held = bill(owner, shop, [line(shop, "Masala dosa", 2), line(shop, "Filter coffee")], hold=True).json()["order"]
    dosa = held["lines"][0]
    assert "Only a custom amount" in str(change(owner, held["id"], gst="add").json())  # no amount line yet
    out = change(owner, held["id"], change=[{"line": dosa["id"], "qty": "3"}]).json()["order"]
    assert out["total_paise"] == 37000
    coffee = out["lines"][1]  # a re-hold writes the lines afresh: ids come from the latest bill
    assert "isn't on this bill" in str(change(owner, held["id"], change=[{"line": dosa["id"], "qty": "1"}]).json())
    out = change(owner, held["id"], change=[{"line": coffee["id"], "remove": True}]).json()["order"]
    assert [li["name"] for li in out["lines"]] == ["Masala dosa"] and out["total_paise"] == 33000
    out = change(owner, held["id"], add=[line(shop, "Veg puff"), {"unit_price_paise": 5000, "description": "Packing"}])
    assert out.status_code == 200 and out.json()["order"]["total_paise"] == 33000 + 4500 + 5000
    out = change(owner, held["id"], amount_paise=8000, description="Packing and delivery").json()["order"]
    packing = next(li for li in out["lines"] if li["name"] == "Packing and delivery")
    assert packing["unit_price_paise"] == 8000 and out["total_paise"] == 33000 + 4500 + 8000
    every = [{"line": li["id"], "remove": True} for li in out["lines"]]
    assert "at least one line" in str(change(owner, held["id"], change=every).json())
    assert change(owner, held["id"]).status_code == 400  # nothing said
    # A held draft is dropped with a reason: voided, never paid.
    void = owner.post(f"/api/orders/{held['id']}/void/", {"reason": "Customer left"}, format="json")
    assert void.status_code == 200 and void.json()["status"] == "void" and void.json()["void_reason"] == "Customer left"
    assert "cancelled" in change(owner, held["id"], amount_paise=100).json()["detail"]


def test_the_kitchen_never_gets_a_custom_amount(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    held = bill(owner, shop, [line(shop, "Masala dosa"), {"unit_price_paise": 50000, "description": "Corkage"}],
                hold=True).json()["order"]
    ticket = owner.post(f"/api/orders/{held['id']}/send-to-kitchen/")
    assert ticket.status_code == 201 and [r["name"] for r in ticket.json()["lines"]] == ["Masala dosa"]
    only = amount_bill(owner, shop, amount_paise=100000, description="Hall booking").json()["order"]
    assert owner.post(f"/api/orders/{only['id']}/send-to-kitchen/").status_code == 400  # nothing to make


def test_voice_take_payment_settles_an_amount_bill(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    order = amount_bill(owner, shop, amount_paise=300000, description="Birthday party", gst="add").json()["order"]
    asked = tool(owner, "take_payment", method="cash")
    assert "₹3,150" in asked["output"]["summary"]
    done = tool(owner, "confirm_action", action_id=asked["actions"][0]["id"])
    assert done["output"]["status"] == "done", done
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        paid = Order.objects.get(id=order["id"])
        assert paid.status == "paid" and paid.total_paise == 315000
        assert paid.lines.get().name == "Birthday party"  # the description and GST came through the payment


def test_pending_bills_a_bills_details_and_last_transactions(shop, api, cashfree):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    company = amount_bill(owner, shop, amount_paise=500000, buyer_name="ABC Company", gst="add",
                          buyer_gstin=BUYER_27).json()["order"]
    counter = bill(cashier, shop, [line(shop, "Masala dosa", 2)], hold=True).json()["order"]
    rows = owner.get("/api/orders/open/").json()
    assert [r["id"] for r in rows] == [company["id"], counter["id"]]  # oldest first
    first = rows[0]
    assert first["name"] == "ABC Company" and first["total_paise"] == 525000 and first["age_minutes"] == 0
    assert first["items"] == "1 × Custom amount" and first["buyer_gstin"] == BUYER_27 and first["upi"] == ""
    assert [r["id"] for r in cashier.get("/api/orders/open/").json()] == [counter["id"]]  # only their own

    shown = tool(owner, "collect_upi", order=company["id"])  # Focus puts the QR up (linked to the bill)
    assert shown["output"]["status"] == "qr_on_screen"
    assert owner.get("/api/orders/open/").json()[0]["upi"] == "waiting"
    details = owner.get(f"/api/orders/{company['id']}/details/").json()
    assert details["title"] == "Tax Invoice" and details["status"] == "open" and details["gst_paise"] == 25000
    assert details["gst_split"] == "CGST + SGST" and details["customer_name"] == "ABC Company"
    assert details["lines"][0]["gst"] == "5% added" and details["lines"][0]["amount_line"] is True
    assert details["upi"][0]["status"] == "pending" and details["payments"] == []

    # The amount changes: the QR for the old total is withdrawn, so nobody pays the wrong amount.
    out = change(owner, company["id"], amount_paise=1200000).json()
    assert out["upi_cancelled"] == 1 and out["order"]["total_paise"] == 1260000
    assert owner.get(f"/api/orders/{company['id']}/details/").json()["upi"][0]["status"] == "cancelled"

    owner.post(f"/api/orders/{counter['id']}/pay/", {"method": "card", "reference": "slip 42"}, format="json")
    txns = owner.get("/api/sales/transactions/").json()
    assert txns[0]["kind"] == "payment" and txns[0]["method"] == "card" and txns[0]["amount_paise"] == 22000
    assert txns[0]["reference"] == "slip 42" and txns[0]["bill_number"]
    assert any(t["kind"] == "upi_qr" and t["status"] == "cancelled" for t in txns)
    assert all(t["method"] == "card" for t in owner.get("/api/sales/transactions/?method=card").json())
    assert len(owner.get("/api/sales/transactions/?limit=1").json()) == 1


def test_by_voice_make_change_read_and_pay_an_amount_bill(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])

    def yes(r):
        assert r["output"].get("status") == "waiting_for_confirmation", r["output"]
        done = tool(owner, "confirm_action", action_id=r["actions"][0]["id"])
        assert done["output"]["status"] == "done", done
        return done

    yes(tool(owner, "prepare_operation", operation_id="orders_amount_create", summary="Bill ABC Company ₹5,000",
             body={"amount_rupees": 5000, "buyer_name": "ABC Company"}))  # the outlet fills itself in
    pending = tool(owner, "read", operation_id="orders_open_list", match="ABC")["output"]["rows"]
    assert len(pending) == 1 and pending[0]["total_rupees"] == 5000
    bill_id = pending[0]["id"]
    yes(tool(owner, "prepare_operation", operation_id="orders_partial_update", path_params={"id": bill_id},
             body={"amount_rupees": 12000}, summary="Make it ₹12,000"))
    yes(tool(owner, "prepare_operation", operation_id="orders_partial_update", path_params={"id": bill_id},
             body={"gst": "add"}, summary="Add GST"))
    details = tool(owner, "read", operation_id="orders_details_retrieve", path_params={"id": bill_id})["output"]
    assert details["data"]["total_rupees"] == 12600 and details["data"]["lines"][0]["gst"] == "5% added"
    yes(tool(owner, "prepare_operation", operation_id="orders_pay_create", path_params={"id": bill_id},
             body={"method": "cash"}, summary="Take ₹12,600 in cash"))
    txns = tool(owner, "read", operation_id="sales_transactions_list")["output"]["rows"]
    assert txns[0]["amount_rupees"] == 12600 and txns[0]["method"] == "cash" and txns[0]["status"] == "paid"
