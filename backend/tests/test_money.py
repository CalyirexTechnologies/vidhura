"""Expenses and profit: bills, claims, petty cash, recurring bills, budgets, P&L, AI receipt reading, export."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def category(shop, main):  # noqa: F811
    from money.models import ExpenseCategory

    with tenant_context(shop["tenant"].id):
        return str(ExpenseCategory.objects.get(main=main).id)


def add(client, shop, **kw):  # noqa: F811
    body = {"location": str(shop["location"].id), "category": category(shop, kw.pop("main", "utilities")),
            "spent_on": timezone.localdate().isoformat(), "amount_paise": 118000, "gst_paise": 18000, **kw}
    return client.post("/api/money/expenses/", body, format="json")


def test_owner_bills_are_approved_and_claims_wait(shop, api):  # noqa: F811
    owner, cashier, manager = (api(shop[k], shop["tenant"]) for k in ("owner", "cashier", "manager"))
    r = add(owner, shop, vendor="BESCOM", bill_number="EB-77")
    assert r.status_code == 201 and r.json()["status"] == "approved"
    assert add(cashier, shop).status_code == 403  # cashiers can't record shop bills
    claim = add(cashier, shop, kind="claim", amount_paise=25000, gst_paise=0, main="supplies", note="Milk").json()
    assert claim["status"] == "pending" and claim["paid_by"] == "staff"
    assert [e["id"] for e in cashier.get("/api/money/expenses/").json()] == [claim["id"]]  # staff see only their own
    assert cashier.post(f"/api/money/expenses/{claim['id']}/decide/", {"approve": True}, format="json").status_code == 403
    approved = manager.post(f"/api/money/expenses/{claim['id']}/decide/", {"approve": True}, format="json").json()
    assert approved["status"] == "approved"
    assert manager.post(f"/api/money/expenses/{claim['id']}/pay-back/").json()["paid_back_at"]


def test_petty_cash_comes_out_of_the_drawer(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    assert add(owner, shop, kind="petty", amount_paise=5000, gst_paise=0).status_code == 400  # drawer closed
    owner.post("/api/drawer/open/", {"location": str(shop["location"].id), "opening_float_paise": 100000}, format="json")
    assert add(owner, shop, kind="petty", amount_paise=5000, gst_paise=0, main="repairs").status_code == 201
    current = owner.get(f"/api/drawer/current/?location={shop['location'].id}").json()
    assert current["figures"]["petty_cash_paise"] == 5000 and current["figures"]["expected_paise"] == 95000


def test_recurring_bills_and_the_profit_and_loss(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    today = timezone.localdate()
    rent = owner.post("/api/money/recurring/", {"name": "Shop rent", "location": str(shop["location"].id),
                                                "category": category(shop, "rent"), "amount_paise": 3_000_000,
                                                "frequency": "monthly",
                                                "starts_on": (today - timedelta(days=3)).isoformat()},
                      format="json").json()
    status = {r["name"]: r for r in owner.get("/api/money/recurring/status/").json()}
    assert status["Shop rent"]["state"] == "overdue"
    due = status["Shop rent"]["next_due"]
    assert owner.post(f"/api/money/recurring/{rent['id']}/pay/", {"due_on": due}, format="json").status_code == 201
    assert owner.post(f"/api/money/recurring/{rent['id']}/pay/", {"due_on": due}, format="json").status_code == 400

    for _ in range(3):
        bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}])
    owner.put("/api/money/budgets/", {"main": "rent", "amount_paise": 2_500_000}, format="json")
    pl = owner.get(f"/api/money/profit/?month={today:%Y-%m}").json()["months"][0]
    rent_row = next(e for e in pl["expenses"] if e["main"] == "rent")
    assert pl["bills"] == 3 and pl["cost_of_goods_paise"] == 9600 and rent_row["amount_paise"] == 3_000_000
    assert rent_row["budget_paise"] == 2_500_000
    assert pl["net_profit_paise"] == pl["gross_profit_paise"] - pl["operating_expenses_paise"]
    assert pl["monthly_fixed_costs_paise"] == 3_000_000 and pl["break_even_sales_paise"] > 0
    assert cashier.get("/api/money/profit/").status_code == 403


def test_ai_reads_a_receipt_into_a_draft(shop, api, model):  # noqa: F811
    from metering.models import CostEvent

    script, calls = model
    owner = api(shop["owner"], shop["tenant"])
    script.append(reply([Block(type="tool_use", id="t1", name="record_expense", input={
        "vendor": "Nandini Milk Parlour", "total_rupees": 472.5, "gst_rupees": 22.5, "main_category": "supplies",
        "date": "2026-11-20", "summary": "Milk 18 L"})], "tool_use"))
    photo = SimpleUploadedFile("bill.jpg", b"\xff\xd8\xff\xe0fakejpeg", content_type="image/jpeg")
    draft = owner.post("/api/money/expenses/read-receipt/", {"receipt": photo}, format="multipart").json()
    assert draft["amount_paise"] == 47250 and draft["gst_paise"] == 2250 and draft["vendor"] == "Nandini Milk Parlour"
    assert draft["category"] == category(shop, "supplies")
    assert calls[0]["messages"][0]["content"][0]["type"] == "image"
    with tenant_context(shop["tenant"].id):
        assert CostEvent.objects.filter(feature="ai.vision").count() == 1


def test_ai_and_home_see_bills_claims_and_profit(shop, api):  # noqa: F811
    from ai import tools
    from home.services import feed

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    today = timezone.localdate()
    owner.post("/api/money/recurring/", {"name": "Shop rent", "location": str(shop["location"].id),
                                         "category": category(shop, "rent"), "amount_paise": 3_000_000,
                                         "frequency": "monthly", "starts_on": (today - timedelta(days=2)).isoformat()},
               format="json")
    add(cashier, shop, kind="claim", amount_paise=25000, gst_paise=0, main="supplies")
    add(owner, shop, main="repairs", amount_paise=60000, gst_paise=0, vendor="Raju Electricals")
    owner.put("/api/money/budgets/", {"main": "repairs", "amount_paise": 50000}, format="json")
    owner_perms = frozenset({"money.expenses.view", "money.expenses.approve", "money.profit.view"})
    with tenant_context(shop["tenant"].id):
        kinds = {i["kind"] for i in feed(set(owner_perms))}
        assert {"bill_overdue", "claims", "over_budget"} <= kinds
        assert not {"bill_overdue", "claims"} & {i["kind"] for i in feed({"money.claims.submit"})}
        spend = tools.run("expenses_overview", {}, tenant=shop["tenant"], perms=owner_perms)
        assert spend["total_rupees"] == 600.0 and spend["waiting_for_approval"]["count"] == 1
        assert spend["regular_bills_due"][0]["state"] == "overdue" and spend["top_vendors"][0]["vendor"] == "Raju Electricals"
        pl = tools.run("profit_and_loss", {"month": f"{today:%Y-%m}", "months": 2}, tenant=shop["tenant"],
                       perms=owner_perms)
        assert len(pl["months"]) == 2 and "net_profit_rupees" in pl["months"][1]
        assert "error" in tools.run("profit_and_loss", {}, tenant=shop["tenant"], perms=frozenset())


def test_receipts_are_private_and_only_open_through_a_signed_link(shop, api, client, settings, tmp_path):  # noqa: F811
    settings.MEDIA_ROOT = tmp_path
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    expense = add(owner, shop, vendor="BESCOM").json()
    page = SimpleUploadedFile("x.html", b"<script>alert(1)</script>", content_type="text/html")
    assert owner.post(f"/api/money/expenses/{expense['id']}/receipt/", {"receipt": page},
                      format="multipart").status_code == 400
    photo = SimpleUploadedFile("bill.jpg", b"\xff\xd8\xff\xe0fakejpeg", content_type="image/jpeg")
    url = owner.post(f"/api/money/expenses/{expense['id']}/receipt/", {"receipt": photo},
                     format="multipart").json()["receipt_url"]
    assert url.startswith("/api/files/")
    opened = client.get(url)  # no login needed: the link itself is the permission, for 15 minutes
    assert opened.status_code == 200 and opened["Content-Type"] == "image/jpeg"
    assert b"".join(opened.streaming_content) == b"\xff\xd8\xff\xe0fakejpeg"
    assert client.get(url[:-6] + "AAAAA/").status_code == 404  # tampered
    with tenant_context(shop["tenant"].id):
        from money.models import Expense

        name = Expense.objects.get(id=expense["id"]).receipt.name
    assert client.get(f"/media/{name}").status_code == 404  # never public
    claim = add(cashier, shop, kind="claim", amount_paise=5000, gst_paise=0).json()
    assert claim["mine"] is True and claim["created_by"]
    assert next(e for e in owner.get("/api/money/expenses/").json() if e["id"] == claim["id"])["mine"] is False


def test_export_for_the_accountant(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    add(owner, shop, vendor="Airtel", main="utilities")
    r = owner.get(f"/api/money/expenses/export/?month={timezone.localdate():%Y-%m}")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv") and b"Airtel" in r.content


def test_any_uploaded_bill_is_filed_as_a_stock_purchase_or_an_expense(shop, api, model):  # noqa: F811
    script, calls = model
    owner = api(shop["owner"], shop["tenant"])
    milk = owner.post("/api/inventory/items/", {"name": "Milk", "unit": "l"}, format="json").json()
    script.append(reply([Block(type="tool_use", id="t1", name="file_bill", input={
        "kind": "stock_purchase", "vendor": "Nandini Milk Parlour", "bill_number": "NM-88", "date": "2026-11-20",
        "total_rupees": 1120, "gst_rupees": 0, "lines": [
            {"printed_name": "TONED MILK 1L", "stock_item": "Milk", "qty": 20, "amount_rupees": 1120},
            {"printed_name": "CURD 500G", "stock_item": "", "qty": 4, "amount_rupees": 120}]})], "tool_use"))
    photo = SimpleUploadedFile("bill.jpg", b"\xff\xd8\xff\xe0fakejpeg", content_type="image/jpeg")
    stock = owner.post("/api/money/bills/read/", {"file": photo}, format="multipart").json()
    assert stock["kind"] == "stock_purchase" and stock["can_save"] is True and stock["unmatched"] == 1
    assert stock["purchase"]["lines"][0] == {"stock_item": milk["id"], "stock_item_name": "Milk",
                                             "printed_name": "TONED MILK 1L", "qty": 20, "amount_paise": 112000,
                                             "gst_paise": 0}
    assert "Milk (L)" in calls[0]["messages"][0]["content"][1]["text"]  # the AI sees the shop's stock list
    script.append(reply([Block(type="tool_use", id="t2", name="file_bill", input={
        "kind": "expense", "vendor": "BESCOM", "bill_number": "EB-1123", "date": "2026-11-15", "total_rupees": 6900,
        "gst_rupees": 0, "expense_group": "utilities", "summary": "Electricity for October"})], "tool_use"))
    pdf = SimpleUploadedFile("eb.pdf", b"%PDF-1.4 fake", content_type="application/pdf")
    bill = owner.post("/api/money/bills/read/", {"file": pdf}, format="multipart").json()
    assert bill["kind"] == "expense" and bill["expense"]["amount_paise"] == 690000
    assert bill["expense"]["category"] == category(shop, "utilities")
    assert calls[1]["messages"][0]["content"][0]["type"] == "document"  # PDFs go to the AI as documents
