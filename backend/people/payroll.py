"""Salaries from attendance: what each person has earned this month, paid in one go into Expenses (salaries).

A monthly salary is paid for the days present plus paid leave, out of the working days in the month (never more
than the full salary). A day rate pays each day present or on paid leave; an hourly rate pays the hours worked.
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record
from tenancy.models import Membership

from .models import LeaveRequest, PayProfile
from .services import month_summary

MONTHS = "January February March April May June July August September October November December".split()


def _paid_leave_days(membership, first: date, nxt: date) -> float:
    from .services import leave_days_in

    return leave_days_in(LeaveRequest.objects.filter(
        membership=membership, status=LeaveRequest.Status.APPROVED, leave_type__paid=True,
        start_date__lt=nxt, end_date__gte=first), first, nxt)


def commission_for(membership, first, nxt, pct) -> int:
    """Commission on the services this person did in [first, nxt): % of the service value before GST."""
    from django.db.models import Sum
    from django.utils import timezone

    from sales.models import OrderLine

    if not pct:
        return 0
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(timezone.datetime.combine(first, timezone.datetime.min.time()), tz)
    end = timezone.make_aware(timezone.datetime.combine(nxt, timezone.datetime.min.time()), tz)
    value = OrderLine.objects.filter(staff=membership, order__status="paid", order__paid_at__gte=start,
                                     order__paid_at__lt=end).aggregate(s=Sum("taxable_paise"))["s"] or 0
    return int(Decimal(value) * Decimal(pct) / 100)


def pay_run(year: int, month: int) -> list[dict]:
    """Everyone with pay set: days present, paid leave, hours, what they've earned, and whether it's paid."""
    from money.models import Expense

    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    paid = {e.source_ref: e for e in Expense.objects.filter(source=Expense.Source.PAYROLL,
                                                           source_ref__endswith=f":{year}-{month:02d}")
            .exclude(status=Expense.Status.VOID)}
    rows = []
    for pay in PayProfile.objects.select_related("membership__user", "membership__role").filter(
            membership__status=Membership.Status.ACTIVE):
        m = pay.membership
        s = month_summary(m, year, month)
        leave = _paid_leave_days(m, first, nxt)
        if pay.basis == PayProfile.Basis.MONTHLY:
            days = min(Decimal(pay.working_days), Decimal(s["days_present"]) + Decimal(str(leave)))
            earned = Decimal(pay.amount_paise) * days / Decimal(pay.working_days or 26)
        elif pay.basis == PayProfile.Basis.DAILY:
            earned = Decimal(pay.amount_paise) * (Decimal(s["days_present"]) + Decimal(str(leave)))
        else:
            earned = Decimal(pay.amount_paise) * Decimal(str(s["hours_worked"]))
        commission = commission_for(m, first, nxt, pay.commission_pct)
        earned = earned + Decimal(commission)
        earned_paise = int((earned / 100).quantize(Decimal(1), ROUND_HALF_UP)) * 100  # whole rupees
        ref = f"{m.id}:{year}-{month:02d}"
        rows.append({
            "membership_id": str(m.id), "name": m.user.name if m.user_id else m.title, "role": m.role.name,
            "basis": pay.basis, "rate_paise": pay.amount_paise, "working_days": pay.working_days,
            "days_present": s["days_present"], "paid_leave_days": leave, "late_days": s["late_days"],
            "hours_worked": s["hours_worked"], "earned_paise": earned_paise,
            "commission_pct": float(pay.commission_pct), "commission_paise": commission,
            "paid": ref in paid, "expense_id": str(paid[ref].id) if ref in paid else None,
        })
    return sorted(rows, key=lambda r: r["name"])


@transaction.atomic
def pay_salaries(year: int, month: int, membership_ids: list[str] | None, by, perms) -> list[dict]:
    """Record the month's salaries as expenses, once per person per month."""
    from money.models import Expense, ExpenseCategory
    from money.services import create_expense
    from tenancy.models import Location

    if "money.expenses.manage" not in perms or "people.pay.view" not in perms:
        raise PermissionDenied("Only someone who sees pay and records expenses can pay salaries.")
    if date(year, month, 1) > timezone.localdate():
        raise ValidationError({"month": "That month hasn't started."})
    category = ExpenseCategory.objects.filter(main="salaries", is_active=True).first()
    if category is None:
        raise ValidationError({"detail": "Add an expense category under Salaries first."})
    default_location = Location.objects.filter(is_active=True).order_by("created_at").first()
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    spent_on = min(timezone.localdate(), nxt - timedelta(days=1))  # a past month's salaries count in that month
    made = []
    for row in pay_run(year, month):
        if row["paid"] or row["earned_paise"] <= 0 or (membership_ids and row["membership_id"] not in membership_ids):
            continue
        m = Membership.objects.get(id=row["membership_id"])
        location = (Location.objects.filter(id__in=m.location_ids()).order_by("created_at").first()
                    if not m.all_locations else None) or default_location
        expense = create_expense({
            "location": location, "category": category, "spent_on": spent_on,
            "amount_paise": row["earned_paise"], "gst_paise": 0, "vendor": row["name"], "paid_by": Expense.PaidBy.BANK,
            "note": f"Salary for {MONTHS[month - 1]} {year}: {row['days_present']} days present"
                    + (f", {row['paid_leave_days']:g} paid leave" if row["paid_leave_days"] else ""),
            "source": Expense.Source.PAYROLL, "source_ref": f"{row['membership_id']}:{year}-{month:02d}",
        }, by, perms)
        made.append({**row, "paid": True, "expense_id": str(expense.id)})
    record("people.salaries_paid", summary=f"Salaries for {MONTHS[month - 1]} {year}: {len(made)} people, "
                                         f"₹{sum(r['earned_paise'] for r in made) / 100:,.0f}")
    return made
