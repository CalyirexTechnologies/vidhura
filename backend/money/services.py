"""Expenses, claims, petty cash, recurring bills, budgets and the monthly profit and loss."""

import base64
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record

from .models import MAIN_CATEGORIES, Budget, Expense, ExpenseCategory, RecurringExpense

MAIN_LABELS = dict(MAIN_CATEGORIES)


def install_starter() -> None:
    """One sub-category per main group, so expenses can be recorded from day one."""
    for main, label in MAIN_CATEGORIES:
        ExpenseCategory.objects.get_or_create(main=main, name=label)


def _rupees(paise) -> str:
    return f"₹{(paise or 0) / 100:,.0f}"


def create_expense(data: dict, membership, perms) -> Expense:
    """Bills are approved at once when the person may approve; claims wait; petty cash comes out of the drawer."""
    from sales.services import open_shift_for

    kind = data.pop("kind", Expense.Kind.BILL)
    can_approve = "money.expenses.approve" in perms
    if kind == Expense.Kind.CLAIM:
        if not ({"money.claims.submit", "money.expenses.manage"} & set(perms)):
            raise PermissionDenied("Your role cannot claim expenses.")
        status = Expense.Status.PENDING
        data["paid_by"] = Expense.PaidBy.STAFF
    else:
        if "money.expenses.manage" not in perms:
            raise PermissionDenied("Your role cannot record expenses.")
        status = Expense.Status.APPROVED if can_approve else Expense.Status.PENDING
    if data.get("gst_paise", 0) > data["amount_paise"]:
        raise ValidationError({"gst_paise": "GST can't be more than the total."})
    shift = None
    if kind == Expense.Kind.PETTY:
        shift = open_shift_for(data["location"])
        if shift is None:
            raise ValidationError({"kind": "Open the cash drawer first; petty cash comes out of it."})
        data["paid_by"] = Expense.PaidBy.CASH
    expense = Expense.objects.create(**data, kind=kind, status=status, shift=shift, created_by=membership,
                                     decided_by=membership if status == Expense.Status.APPROVED else None,
                                     decided_at=timezone.now() if status == Expense.Status.APPROVED else None)
    record("money.expense_added", entity=expense,
           summary=f"{expense.get_kind_display()}: {_rupees(expense.amount_paise)} for {expense.category.name}"
                   f"{f' ({expense.vendor})' if expense.vendor else ''}",
           after={"status": status, "amount_paise": expense.amount_paise})
    return expense


def decide(expense: Expense, approve: bool, membership, perms, reason: str = "") -> Expense:
    if "money.expenses.approve" not in perms:
        raise PermissionDenied("Only someone who approves expenses can do this.")
    if expense.created_by_id == membership.id and expense.kind == Expense.Kind.CLAIM:
        raise PermissionDenied("Someone else has to approve your own claim.")
    if expense.status != Expense.Status.PENDING:
        raise ValidationError({"detail": "This expense is already decided."})
    expense.status = Expense.Status.APPROVED if approve else Expense.Status.REJECTED
    expense.decided_by, expense.decided_at = membership, timezone.now()
    if not approve:
        expense.void_reason = reason
    expense.save()
    record(f"money.expense_{expense.status}", entity=expense,
           summary=f"Expense {expense.status}: {_rupees(expense.amount_paise)} for {expense.category.name}")
    return expense


def pay_back(expense: Expense, membership, perms) -> Expense:
    if "money.expenses.approve" not in perms:
        raise PermissionDenied("Only someone who approves expenses can pay back claims.")
    if expense.kind != Expense.Kind.CLAIM or expense.status != Expense.Status.APPROVED or expense.paid_back_at:
        raise ValidationError({"detail": "Only an approved claim that hasn't been paid back can be paid back."})
    expense.paid_back_at = timezone.now()
    expense.save(update_fields=["paid_back_at", "updated_at"])
    record("money.claim_paid_back", entity=expense, summary=f"Claim of {_rupees(expense.amount_paise)} paid back")
    return expense


def void(expense: Expense, reason: str, membership, perms) -> Expense:
    if "money.expenses.approve" not in perms:
        raise PermissionDenied("Only someone who approves expenses can cancel one.")
    if not reason.strip():
        raise ValidationError({"reason": "Say why."})
    if expense.status == Expense.Status.VOID:
        raise ValidationError({"detail": "Already cancelled."})
    if expense.source == Expense.Source.PURCHASE:
        raise ValidationError({"detail": "This came from a stock purchase. Reverse the purchase in Stock, and "
                                         "this goes with it."})
    expense.status, expense.void_reason = Expense.Status.VOID, reason
    expense.save(update_fields=["status", "void_reason", "updated_at"])
    record("money.expense_void", entity=expense, summary=f"Expense cancelled: {reason}")
    return expense


# ---- recurring bills ---------------------------------------------------------------------------------------------------

def _add(d: date, frequency: str, n: int = 1) -> date:
    if frequency == RecurringExpense.Frequency.WEEKLY:
        return d + timedelta(weeks=n)
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}[frequency] * n
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return date(year, month, 28)


def due_dates(bill: RecurringExpense, until: date) -> list[date]:
    out, d, n = [], bill.starts_on, 0
    while d <= until and n < 400:
        out.append(d)
        n += 1
        d = _add(bill.starts_on, bill.frequency, n)
    return out


def recurring_status(today: date | None = None, location_ids=None) -> list[dict]:
    """Every active recurring bill with its next unpaid due date: overdue, due soon or upcoming."""
    today = today or timezone.localdate()
    rows = []
    bills = RecurringExpense.objects.filter(is_active=True).select_related("category", "location")
    if location_ids is not None:
        bills = bills.filter(location_id__in=location_ids)
    for bill in bills:
        paid = set(Expense.objects.filter(recurring=bill, status=Expense.Status.APPROVED)
                   .values_list("due_on", flat=True))
        dates = due_dates(bill, today + timedelta(days=40))
        unpaid = [d for d in dates if d not in paid]
        nxt = unpaid[0] if unpaid else None
        state = "upcoming"
        if nxt and nxt < today:
            state = "overdue"
        elif nxt and nxt <= today + timedelta(days=7):
            state = "due_soon"
        rows.append({"id": str(bill.id), "name": bill.name, "amount_paise": bill.amount_paise,
                     "frequency": bill.frequency, "category": bill.category.name, "location": bill.location.name,
                     "category_id": str(bill.category_id), "location_id": str(bill.location_id),
                     "next_due": nxt, "state": state if nxt else "paid_up",
                     "overdue_count": sum(1 for d in unpaid if d < today)})
    order = {"overdue": 0, "due_soon": 1, "upcoming": 2, "paid_up": 3}
    return sorted(rows, key=lambda r: (order[r["state"]], r["next_due"] or date.max))


def pay_recurring(bill: RecurringExpense, due_on: date, membership, perms, paid_by: str = "upi") -> Expense:
    if due_on not in due_dates(bill, due_on):
        raise ValidationError({"due_on": "That isn't one of this bill's due dates."})
    if Expense.objects.filter(recurring=bill, due_on=due_on, status=Expense.Status.APPROVED).exists():
        raise ValidationError({"due_on": "That due date is already paid."})
    return create_expense({"location": bill.location, "category": bill.category, "spent_on": timezone.localdate(),
                           "amount_paise": bill.amount_paise, "vendor": bill.vendor, "paid_by": paid_by,
                           "recurring": bill, "due_on": due_on, "note": f"{bill.name} due {due_on}"},
                          membership, perms)


# ---- profit and loss ---------------------------------------------------------------------------------------------------

def month_range(year: int, month: int) -> tuple[date, date]:
    first = date(year, month, 1)
    return first, (date(year + (month == 12), month % 12 + 1, 1))


def profit_and_loss(year: int, month: int, location_ids=None) -> dict:
    """Sales and cost of goods from bills; expenses by group; net profit; budgets; break-even."""
    from sales.models import Order, OrderLine

    first, nxt = month_range(year, month)
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(timezone.datetime.combine(first, timezone.datetime.min.time()), tz)
    end = timezone.make_aware(timezone.datetime.combine(nxt, timezone.datetime.min.time()), tz)
    orders = Order.objects.filter(status="paid", paid_at__gte=start, paid_at__lt=end)
    expenses = Expense.objects.filter(status=Expense.Status.APPROVED, spent_on__gte=first, spent_on__lt=nxt)
    if location_ids is not None:
        orders, expenses = orders.filter(location_id__in=location_ids), expenses.filter(location_id__in=location_ids)
    sales = orders.aggregate(net=Sum("taxable_paise"), gross=Sum("total_paise"), refunded=Sum("refunded_paise"),
                             bills=Count("id"))
    lines = OrderLine.objects.filter(order__in=orders)
    costed = lines.exclude(unit_cost_paise__isnull=True)
    cogs = int(costed.aggregate(c=Sum(F("unit_cost_paise") * F("qty")))["c"] or 0)
    costed_sales = int(costed.aggregate(s=Sum("taxable_paise"))["s"] or 0)
    net_sales = int(sales["net"] or 0)
    coverage = round(costed_sales * 100 / net_sales, 1) if net_sales else None
    by_main = {row["category__main"]: int(row["s"]) for row in expenses.values("category__main").annotate(
        s=Sum(F("amount_paise") - F("gst_paise")))}
    # Ingredients bought are already counted as cost of goods when bills carry item costs; keep them visible
    # but out of the total to avoid counting them twice.
    supplies_in_cogs = coverage is not None and coverage >= 80
    operating = sum(v for k, v in by_main.items() if not (k == "supplies" and supplies_in_cogs))
    gross_profit = net_sales - cogs
    net_profit = gross_profit - operating
    budgets = {b.main: b.amount_paise for b in Budget.objects.filter(location__isnull=True)}
    margin_pct = (gross_profit / net_sales) if net_sales else None
    fixed = sum(r.amount_paise * {"weekly": Decimal("4.33"), "monthly": 1, "quarterly": Decimal(1) / 3,
                                   "yearly": Decimal(1) / 12}[r.frequency]
                for r in RecurringExpense.objects.filter(is_active=True))
    return {
        "year": year, "month": month, "bills": sales["bills"] or 0,
        "sales_paise": int(sales["gross"] or 0) - int(sales["refunded"] or 0),
        "net_sales_paise": net_sales, "cost_of_goods_paise": cogs, "cost_coverage_pct": coverage,
        "gross_profit_paise": gross_profit,
        "expenses": [{"main": k, "label": MAIN_LABELS[k], "amount_paise": by_main.get(k, 0),
                      "budget_paise": budgets.get(k), "counted_in_cost_of_goods": k == "supplies" and supplies_in_cogs}
                     for k, _ in MAIN_CATEGORIES],
        "operating_expenses_paise": operating, "net_profit_paise": net_profit,
        "net_margin_pct": round(net_profit * 100 / net_sales, 1) if net_sales else None,
        "monthly_fixed_costs_paise": int(fixed),
        "break_even_sales_paise": int(Decimal(fixed) / Decimal(margin_pct)) if margin_pct and margin_pct > 0 else None,
    }


def over_budget(year: int, month: int) -> list[dict]:
    """Main groups whose spending this month (before GST) has gone past their monthly budget."""
    first, nxt = month_range(year, month)
    spent = {row["category__main"]: int(row["s"]) for row in Expense.objects.filter(
        status=Expense.Status.APPROVED, spent_on__gte=first, spent_on__lt=nxt).values("category__main").annotate(
        s=Sum(F("amount_paise") - F("gst_paise")))}
    return [{"main": b.main, "label": MAIN_LABELS[b.main], "spent_paise": spent.get(b.main, 0),
             "budget_paise": b.amount_paise}
            for b in Budget.objects.filter(location__isnull=True) if spent.get(b.main, 0) > b.amount_paise]


def _rupees(paise: int) -> str:
    return f"₹{paise / 100:,.0f}" if abs(paise) >= 10000 else f"₹{paise / 100:,.2f}"


def budget_status(main: str, *, planned_paise: int = 0, year: int | None = None, month: int | None = None) -> dict:
    """One spending group's monthly budget (whole business) against what it has spent this month (approved, before
    GST; campaigns that went out are booked as marketing expenses), and what a planned spend (a campaign about to
    go) would leave. budget_paise is None when no budget is set. `line` says it in one sentence."""
    today = timezone.localdate()
    first, nxt = month_range(year or today.year, month or today.month)
    label = MAIN_LABELS.get(main, main.title())
    b = Budget.objects.filter(main=main, location__isnull=True).first()
    spent = int(Expense.objects.filter(status=Expense.Status.APPROVED, category__main=main, spent_on__gte=first,
                                       spent_on__lt=nxt).aggregate(s=Sum(F("amount_paise") - F("gst_paise")))["s"] or 0)
    budget = b.amount_paise if b else None
    left = None if budget is None else budget - spent
    after = None if left is None else left - planned_paise
    if budget is None:
        line = f"No {label.lower()} budget is set for this month ({_rupees(spent)} spent so far)."
    else:
        line = f"{label} budget this month: {_rupees(spent)} spent of {_rupees(budget)}"
        if planned_paise:
            line += f"; this one is about {_rupees(planned_paise)}"
            line += f", leaving {_rupees(after)}." if after >= 0 else f", which would go {_rupees(-after)} over."
        else:
            line += f", {_rupees(left)} left." if left >= 0 else f", {_rupees(-left)} over."
    return {"main": main, "label": label, "budget_paise": budget, "spent_paise": spent, "left_paise": left,
            "planned_paise": planned_paise, "left_after_paise": after,
            "pct": round(spent * 100 / budget, 1) if budget else None,
            "over": bool(budget is not None and spent > budget),
            "over_after": bool(after is not None and after < 0), "line": line}


def budgets_overview() -> list[dict]:
    """Every group with a monthly budget: spent, left and whether it is over (what Home, the reports and the AI say)."""
    return [budget_status(b.main) for b in Budget.objects.filter(location__isnull=True).order_by("main")]


def budget_warning(main: str) -> str:
    """One sentence when a group has gone over its budget this month, else ''."""
    s = budget_status(main)
    return over_line(s) if s["over"] else ""


def over_line(s: dict) -> str:
    """'Marketing is over budget this month: ₹6,000 spent of ₹5,000, ₹1,000 over.' for a budget_status()."""
    return (f"{s['label']} is over budget this month: {_rupees(s['spent_paise'])} spent of "
            f"{_rupees(s['budget_paise'])}, {_rupees(s['spent_paise'] - s['budget_paise'])} over.")


def expenses_overview(year: int, month: int, location_ids=None) -> dict:
    """What the AI reads to talk about spending: totals, groups, vendors, petty cash, claims, regular bills."""
    first, nxt = month_range(year, month)
    qs = Expense.objects.filter(spent_on__gte=first, spent_on__lt=nxt)
    if location_ids is not None:
        qs = qs.filter(location_id__in=location_ids)
    approved = qs.filter(status=Expense.Status.APPROVED)
    totals = approved.aggregate(total=Sum("amount_paise"), gst=Sum("gst_paise"), n=Count("id"))
    groups = [{"group": MAIN_LABELS[r["category__main"]], "amount_paise": int(r["s"]), "count": r["n"]}
              for r in approved.values("category__main").annotate(s=Sum("amount_paise"), n=Count("id")).order_by("-s")]
    vendors = [{"vendor": r["vendor"], "amount_paise": int(r["s"]), "count": r["n"]}
               for r in approved.exclude(vendor="").values("vendor").annotate(s=Sum("amount_paise"), n=Count("id"))
               .order_by("-s")[:5]]
    petty = approved.filter(kind=Expense.Kind.PETTY).aggregate(s=Sum("amount_paise"), n=Count("id"))
    pending = Expense.objects.filter(status=Expense.Status.PENDING)
    unpaid_claims = Expense.objects.filter(kind=Expense.Kind.CLAIM, status=Expense.Status.APPROVED,
                                           paid_back_at__isnull=True)
    if location_ids is not None:
        pending, unpaid_claims = pending.filter(location_id__in=location_ids), unpaid_claims.filter(
            location_id__in=location_ids)
    bills = [r for r in recurring_status(location_ids=location_ids) if r["state"] in ("overdue", "due_soon")]
    return {
        "year": year, "month": month, "expenses": totals["n"], "total_paise": int(totals["total"] or 0),
        "gst_input_credit_paise": int(totals["gst"] or 0), "by_group": groups, "top_vendors": vendors,
        "petty_cash_paise": int(petty["s"] or 0), "petty_cash_count": petty["n"],
        "waiting_for_approval": {"count": pending.count(),
                                 "amount_paise": int(pending.aggregate(s=Sum("amount_paise"))["s"] or 0)},
        "claims_to_pay_back": {"count": unpaid_claims.count(),
                               "amount_paise": int(unpaid_claims.aggregate(s=Sum("amount_paise"))["s"] or 0)},
        "regular_bills_due": [{"name": r["name"], "amount_paise": r["amount_paise"], "state": r["state"],
                               "next_due": r["next_due"].isoformat(), "overdue_count": r["overdue_count"]}
                              for r in bills],
        "over_budget": over_budget(year, month),
    }


# ---- AI: read a receipt ------------------------------------------------------------------------------------------------

RECEIPT_TOOL = {
    "name": "record_expense",
    "description": "Record what this receipt or bill says.",
    "input_schema": {"type": "object", "properties": {
        "vendor": {"type": "string"}, "vendor_gstin": {"type": "string"},
        "bill_number": {"type": "string"}, "date": {"type": "string", "description": "YYYY-MM-DD"},
        "total_rupees": {"type": "number"}, "gst_rupees": {"type": "number"},
        "main_category": {"type": "string", "enum": [k for k, _ in MAIN_CATEGORIES]},
        "summary": {"type": "string", "description": "What was bought, in a few words"},
    }, "required": ["total_rupees", "main_category"]},
}


def read_receipt(image_bytes: bytes, media_type: str) -> dict:
    """Claude reads a receipt photo and fills in an expense for a person to check. Nothing is saved here."""
    from django.conf import settings

    from ai import llm

    message = llm.create(
        feature="ai.vision", model=settings.AI["FAST_MODEL"], max_tokens=600, tools=[RECEIPT_TOOL],
        system="You read Indian shop receipts and bills. Copy what is printed; never guess numbers that aren't there.",
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.b64encode(image_bytes).decode()}},
            {"type": "text", "text": "Read this receipt and call record_expense."},
        ]}],
    )
    for block in message.content:
        if getattr(block, "type", "") == "tool_use":
            data = dict(block.input or {})
            out = {"vendor": data.get("vendor", ""), "vendor_gstin": (data.get("vendor_gstin") or "")[:15],
                   "bill_number": data.get("bill_number", ""), "spent_on": data.get("date") or None,
                   "amount_paise": int(round(float(data.get("total_rupees") or 0) * 100)),
                   "gst_paise": int(round(float(data.get("gst_rupees") or 0) * 100)),
                   "main_category": data.get("main_category", "admin"), "note": data.get("summary", "")}
            return out
    raise ValidationError({"detail": "Couldn't read that receipt. Try a clearer photo."})

