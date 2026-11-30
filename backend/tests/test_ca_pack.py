"""For your CA: GST figures, registers and the ZIP to send."""

import io
import zipfile

import pytest
from django.utils import timezone

from .test_sales import bill, gstin_check_char, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_the_accounts_pack_has_gst_figures_and_registers(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}])
    b2b = bill(cashier, shop, [line(shop, "Masala dosa")], buyer_gstin="29AAACB1234C1Z" + gstin_check_char("29AAACB1234C1Z"),
               payments=[{"method": "upi", "amount_paise": 11000}])
    owner.post("/api/money/expenses/", {"location": str(shop["location"].id), "category": _cat(shop),
                                        "spent_on": timezone.localdate().isoformat(), "amount_paise": 118000,
                                        "gst_paise": 18000, "vendor": "Raju Electricals",
                                        "vendor_gstin": "29AABCR1234E1Z5"}, format="json")
    month = f"{timezone.localdate():%Y-%m}"
    pack = owner.get(f"/api/money/ca-pack/?month={month}").json()
    g1 = pack["gstr1"]
    assert g1["totals"]["bills"] == 2 and g1["documents"]["issued"] == 2
    assert b2b.status_code == 201, b2b.json()
    assert g1["b2b_count"] == 1 and g1["b2b"][0]["gstin"].startswith("29AAACB")
    assert sum(r["taxable_paise"] for r in g1["hsn"]) == g1["totals"]["taxable_paise"]
    g3 = pack["gstr3b"]
    assert g3["itc_expenses_paise"] == 18000 and g3["output_tax_paise"] == (
        g1["totals"]["cgst_paise"] + g1["totals"]["sgst_paise"] + g1["totals"]["igst_paise"])
    assert pack["registers"]["expenses"]["rows"] == 1 and pack["label"]
    z = owner.get(f"/api/money/ca-pack/?month={month}&download=1")
    assert z.status_code == 200 and z["Content-Type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "03-gstr1-hsn-summary.csv" in names and "10-sales-register.csv" in names and "README.txt" in names
    assert cashier.get(f"/api/money/ca-pack/?month={month}").status_code == 403
    q = owner.get("/api/money/ca-pack/?quarter=2026-Q3").json()
    assert q["start"] == "2026-10-01" and q["end"] == "2026-12-31"


def _cat(shop):  # noqa: F811
    from core.context import tenant_context
    from money.models import ExpenseCategory

    with tenant_context(shop["tenant"].id):
        return str(ExpenseCategory.objects.get(main="repairs").id)


# ---- what a CA checks: identity, scheme-aware GST payable, credit notes, receipts, dues as at period end -------------

def _expense(owner, shop, main, amount, gst=0, gstin="", vendor="", spent_on=None):  # noqa: F811
    from core.context import tenant_context
    from money.models import ExpenseCategory

    with tenant_context(shop["tenant"].id):
        cat = str(ExpenseCategory.objects.get(main=main).id)
    r = owner.post("/api/money/expenses/", {"location": str(shop["location"].id), "category": cat,
                                            "spent_on": (spent_on or timezone.localdate()).isoformat(),
                                            "amount_paise": amount, "gst_paise": gst, "vendor": vendor,
                                            "vendor_gstin": gstin}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _month():
    return f"{timezone.localdate():%Y-%m}"


def test_identity_and_a_restaurant_pays_output_tax_plus_reverse_charge_without_itc(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}])
    _expense(owner, shop, "repairs", 118000, 18000, "29AABCR1234E1Z5", "Raju Electricals")
    _expense(owner, shop, "rent", 1700000, vendor="Landlord")  # unregistered landlord: reverse charge at 18%
    pack = owner.get(f"/api/money/ca-pack/?month={_month()}").json()
    who = pack["identity"]
    assert who["gstin"] == shop["location"].gstin and who["pan"] == shop["location"].gstin[2:12]
    assert who["financial_year"].startswith("FY") and who["scheme"] == "regular" and who["legal_name"]
    g3 = pack["gstr3b"]
    assert g3["rcm"]["tax_paise"] == 306000 and g3["rcm"]["cgst_paise"] == g3["rcm"]["sgst_paise"] == 153000
    assert g3["itc_total_paise"] == 0 and g3["itc_ineligible_paise"] == 18000 + 306000
    assert "Restaurant" in g3["itc_reason"]
    assert g3["net_payable_paise"] == g3["output_tax_paise"] + 306000  # ITC is not set off against output tax
    assert pack["registers"]["rcm"]["rows"] == 1
    z = zipfile.ZipFile(io.BytesIO(owner.get(f"/api/money/ca-pack/?month={_month()}&download=1").content))
    readme = z.read("README.txt").decode()
    assert shop["location"].gstin in readme and who["pan"] in readme and who["financial_year"] in readme
    assert "08-reverse-charge.csv" in z.namelist() and "07-receipts-by-mode.csv" in z.namelist()


def test_a_business_charging_18_percent_sets_off_its_itc(shop, api):  # noqa: F811
    from catalog.models import Item
    from core.context import tenant_context

    with tenant_context(shop["tenant"].id):
        Item.objects.filter(id=shop["items"]["Masala dosa"].id).update(tax_bp=1800)
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    r = bill(cashier, shop, [line(shop, "Masala dosa", 10)], payments=[{"method": "upi", "amount_paise": 110000}])
    assert r.status_code == 201, r.json()
    _expense(owner, shop, "repairs", 11800, 1800, "29AABCR1234E1Z5", "Raju Electricals")
    _expense(owner, shop, "rent", 100000, vendor="Landlord")
    g3 = owner.get(f"/api/money/ca-pack/?month={_month()}").json()["gstr3b"]
    assert g3["itc_total_paise"] == 1800 + 18000 and g3["itc_ineligible_paise"] == 0
    assert g3["output_after_itc_paise"] == max(g3["output_tax_paise"] - g3["itc_total_paise"], 0)
    assert g3["net_payable_paise"] == g3["output_after_itc_paise"] + 18000  # reverse charge is still paid in cash


def test_a_composition_dealer_pays_on_turnover_and_no_reverse_charge_on_rent(shop, api):  # noqa: F811
    from core.context import tenant_context
    from tenancy.models import Location

    with tenant_context(shop["tenant"].id):
        Location.objects.filter(id=shop["location"].id).update(gst_scheme="composition")
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "cash", "amount_paise": 22000}])
    _expense(owner, shop, "rent", 1700000, vendor="Landlord")
    g3 = owner.get(f"/api/money/ca-pack/?month={_month()}").json()["gstr3b"]
    assert g3["scheme"] == "composition" and g3["rcm"]["tax_paise"] == 0 and g3["itc_total_paise"] == 0
    assert g3["composition"]["turnover_paise"] == 22000 and g3["composition"]["tax_paise"] == 1100  # 5% restaurant
    assert g3["net_payable_paise"] == 1100


def test_credit_notes_cancelled_bills_and_receipts(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    gstin = "29AAACB1234C1Z" + gstin_check_char("29AAACB1234C1Z")
    b2b = bill(cashier, shop, [line(shop, "Masala dosa", 2)], buyer_gstin=gstin, customer_name="Acme Pvt Ltd",
               payments=[{"method": "upi", "amount_paise": 22000}]).json()["order"]
    b2c = bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[
        {"method": "cash", "amount_paise": 10000}, {"method": "card", "amount_paise": 12000}]).json()["order"]
    gone = bill(cashier, shop, [line(shop, "Masala dosa")],
                payments=[{"method": "upi", "amount_paise": 11000}]).json()["order"]
    assert owner.post(f"/api/orders/{gone['id']}/void/", {"reason": "Wrong table"}, format="json").status_code == 200
    for o in (b2b, b2c):
        r = owner.post(f"/api/orders/{o['id']}/refund/", {"amount_paise": 11000, "method": "upi", "reason": "Not served"},
                       format="json")
        assert r.status_code == 201, r.json()
    pack = owner.get(f"/api/money/ca-pack/?month={_month()}").json()
    g1, g3 = pack["gstr1"], pack["gstr3b"]
    assert len(g1["cdnr"]) == 1 and g1["cdnr"][0]["gstin"] == gstin
    assert g1["cdnr"][0]["original_bill"] == b2b["bill_number"]
    assert g1["b2cs"][0]["credit_notes_taxable_paise"] == 10476
    cn_tax = sum(c["cgst_paise"] + c["sgst_paise"] + c["igst_paise"] for c in g1["credit_notes"])
    assert cn_tax == g3["credit_note_tax_paise"] and g3["output_tax_paise"] == g3["output_tax_gross_paise"] - cn_tax
    assert sum(r["taxable_paise"] for r in g1["hsn"]) == g1["net_totals"]["taxable_paise"] == g3["outward_taxable_paise"]
    invoices, notes = g1["documents_table"]
    assert (invoices["total"], invoices["cancelled"], invoices["net_issued"]) == (3, 1, 2)
    assert notes["nature"] == "Credit note" and notes["total"] == 2 and notes["cancelled"] == 0
    assert g1["cancelled_bills"][0]["reason"] == "Wrong table"
    rc = pack["receipts"]
    by = {r["mode"]: r for r in rc["rows"]}
    assert rc["reconciles"] and rc["sales_total_paise"] == 44000 and rc["split_bills"] == 1
    assert by["CASH"]["on_bills_paise"] == 10000 and by["CARD"]["on_bills_paise"] == 12000
    assert by["UPI"]["on_bills_paise"] == 22000 and by["UPI"]["refunds_paid_paise"] == 22000


def test_purchases_are_not_repeated_in_expenses_and_dues_are_as_at_period_end(shop, api):  # noqa: F811
    from datetime import timedelta

    from core.context import tenant_context
    from inventory import services as inv
    from inventory.models import StockItem, Supplier
    from tenancy.models import Membership

    owner = api(shop["owner"], shop["tenant"])
    last_month_day = timezone.localdate().replace(day=1) - timedelta(days=1)
    with tenant_context(shop["tenant"].id):
        boss = Membership.objects.get(user=shop["owner"])
        sup = Supplier.objects.create(name="Fresh Farms", gstin="29AABCF1234D1Z" + gstin_check_char("29AABCF1234D1Z"),
                                      credit_days=7)
        milk = StockItem.objects.create(name="Milk", unit="l")
        p = inv.save_purchase({"location": shop["location"], "supplier": sup, "invoice_number": "FF-1",
                               "invoice_date": last_month_day},
                              [{"stock_item": milk, "qty": 10, "amount_paise": 50000, "gst_paise": 2500}], boss)
        inv.post_purchase(p, boss, {"inventory.stock.manage"})
        inv.pay_supplier(sup, 52500, "bank", "NEFT", "", boss)  # paid this month
    last = owner.get(f"/api/money/ca-pack/?month={last_month_day:%Y-%m}").json()
    assert last["registers"]["purchases"]["rows"] == 1 and last["registers"]["expenses"]["rows"] == 0
    assert last["registers"]["purchase_expenses_not_repeated"] == 1
    recon = {r["line"].split(" (")[0]: r for r in last["reconciliation"]}
    assert recon["Total of the three registers"]["total_paise"] == recon[
        "Approved expenses in Vidhura"]["total_paise"] == 52500
    assert last["as_at"] == last_month_day.isoformat()
    assert last["payables_paise"] == 52500 and last["payables"][0]["supplier"] == "Fresh Farms"  # paid after month end
    now = owner.get(f"/api/money/ca-pack/?month={_month()}").json()
    assert now["payables_paise"] == 0
    assert now["stock"]["closing_paise"] == 50000  # 10 l at Rs 50 before GST, in stock from when it was posted
