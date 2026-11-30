"""Every module feeds Expenses: stock purchases and salaries show up there by themselves, once."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_salaries_come_from_attendance_and_are_paid_once(shop, api):  # noqa: F811
    from people.models import ClockEvent

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from tenancy.models import Membership

        member = Membership.objects.get(user=shop["cashier"])
        today = timezone.localdate()
        for d in range(3):  # three days in this month, eight hours each
            day = today.replace(day=1) + timedelta(days=d)
            if day > today:
                break
            start = timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time())) + timedelta(hours=9)
            ClockEvent.objects.create(membership=member, location=shop["location"], kind="in", at=start, source="counter")
            ClockEvent.objects.create(membership=member, location=shop["location"], kind="out",
                                      at=start + timedelta(hours=8), source="counter")
    assert owner.put("/api/people/pay/", {"membership": str(member.id), "basis": "monthly", "amount_paise": 2_600_000,
                                          "working_days": 26}, format="json").status_code == 200
    month = f"{today:%Y-%m}"
    run = owner.get(f"/api/people/payroll/?month={month}").json()
    row = next(p for p in run["people"] if p["membership_id"] == str(member.id))
    days = min(3, today.day)
    assert row["days_present"] == days and row["earned_paise"] == 100_000 * days and row["paid"] is False
    assert cashier.post("/api/people/payroll/", {"month": month}, format="json").status_code == 403
    paid = owner.post("/api/people/payroll/", {"month": month}, format="json").json()
    assert paid["total_paise"] == 100_000 * days
    assert owner.post("/api/people/payroll/", {"month": month}, format="json").json()["paid"] == []  # once only
    with tenant_context(shop["tenant"].id):
        from money.models import Expense

        e = Expense.objects.get(source="payroll")
        assert e.category.main == "salaries" and e.status == "approved" and "days present" in e.note


def test_a_stock_purchase_shows_in_expenses_and_a_reversal_cancels_it(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    milk = owner.post("/api/inventory/items/", {"name": "Milk", "unit": "l"}, format="json").json()
    sup = owner.post("/api/inventory/suppliers/", {"name": "Nandini"}, format="json").json()
    draft = owner.post("/api/inventory/purchases/", {"location": str(shop["location"].id), "supplier": sup["id"],
                                                     "invoice_number": "N-1", "invoice_date": str(timezone.localdate()),
                                                     "lines": [{"stock_item": milk["id"], "qty": "10",
                                                                "amount_paise": 56000}]}, format="json").json()
    owner.post(f"/api/inventory/purchases/{draft['id']}/post/")
    expenses = owner.get("/api/money/expenses/").json()
    linked = next(e for e in expenses if e["source"] == "purchase")
    assert linked["amount_paise"] == 56000 and linked["vendor"] == "Nandini" and linked["main"] == "supplies"
    owner.post(f"/api/inventory/purchases/{draft['id']}/reverse/", {"reason": "Wrong supplier"}, format="json")
    assert next(e for e in owner.get("/api/money/expenses/").json() if e["source"] == "purchase")["status"] == "void"
