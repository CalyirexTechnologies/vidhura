"""Demo expenses for the demo businesses (dev only, fictional).

Sized from each business's own sales so the profit statement looks like a real small business: rent, salaries,
electricity and internet as regular bills (electricity left unpaid this month so it shows as overdue), weekly
supplies, packaging, a repair, some marketing, a claim waiting for approval and one waiting to be paid back.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.utils import timezone

from core.context import tenant_context
from money.models import Budget, Expense, ExpenseCategory, RecurringExpense
from money.services import due_dates, install_starter
from sales.models import CashShift, Order
from tenancy.models import Location, Membership, Tenant


def _round(paise: int, to: int = 50000) -> int:
    """Round to the nearest ₹500, the way people quote rent and salaries."""
    return max(to, round(paise / to) * to)


class Command(BaseCommand):
    help = "Create demo expenses, regular bills and budgets (dev only). --reset replaces existing ones."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true")

    def handle(self, *args, **opts):
        for tenant_id, name in Tenant.objects.using("platform").values_list("id", "name"):
            with tenant_context(tenant_id):
                if Expense.objects.exists() and not opts["reset"]:
                    self.stdout.write(f"{name}: has expenses already (use --reset)")
                    continue
                Expense.objects.all().delete()
                RecurringExpense.objects.all().delete()
                Budget.objects.all().delete()
                n = self._seed()
            self.stdout.write(f"{name}: {n} expenses")

    def _seed(self) -> int:
        install_starter()
        today = timezone.localdate()
        location = Location.objects.order_by("created_at").first()
        if location is None:
            return 0
        cat = {c.main: c for c in ExpenseCategory.objects.all()}
        owner = Membership.objects.filter(role__key="owner").first()
        staff = list(Membership.objects.filter(status=Membership.Status.ACTIVE)
                     .exclude(role__key__in=["owner", "accountant", "viewer"]).order_by("created_at")[:2])
        since = timezone.now() - timedelta(days=30)
        monthly_sales = Order.objects.filter(status="paid", paid_at__gte=since, location=location) \
            .aggregate(s=Sum("taxable_paise"))["s"] or 30_000_000  # ₹3 lakh when there are no bills yet
        first_this_month = today.replace(day=1)
        start = (first_this_month - timedelta(days=1)).replace(day=1)  # the first of last month
        count = 0

        def expense(main, day, amount, gst=0, **kw):
            nonlocal count
            kw.setdefault("status", Expense.Status.APPROVED)
            Expense.objects.create(location=location, category=cat[main], spent_on=day, amount_paise=amount,
                                   gst_paise=gst, created_by=kw.pop("by", owner),
                                   decided_by=owner if kw["status"] == Expense.Status.APPROVED else None,
                                   decided_at=timezone.now() if kw["status"] == Expense.Status.APPROVED else None,
                                   **kw)
            count += 1

        # Regular bills: due dates from last month up to today; electricity this month is left unpaid.
        bills = [
            ("Shop rent", "rent", _round(monthly_sales * 10 // 100), 5, "Lakshmi Properties", "bank"),
            ("Staff salaries", "salaries", _round(monthly_sales * 22 // 100), 1, "", "bank"),
            ("Electricity", "utilities", _round(monthly_sales * 4 // 100, 10000), 15, "BESCOM", "upi"),
            ("Internet", "utilities", 99900, today.day + 4 if today.day <= 24 else 28, "Airtel Xstream", "upi"),
        ]
        for name, main, amount, day, vendor, paid_by in bills:
            bill = RecurringExpense.objects.create(name=name, location=location, category=cat[main],
                                                   amount_paise=amount, starts_on=start.replace(day=min(day, 28)),
                                                   vendor=vendor)
            for due in due_dates(bill, today):
                if name == "Electricity" and due >= first_this_month:
                    continue
                gst = round(amount * 18 / 118) if name == "Internet" else 0
                expense(main, due, amount, gst, vendor=vendor, paid_by=paid_by, recurring=bill, due_on=due,
                        note=f"{name} due {due}")

        # Weekly supplies and packaging, a repair, marketing and admin over the two months.
        weekly_supplies = _round(monthly_sales * 30 // 100 // 4, 10000)
        day, i = start, 0
        while day <= today:
            expense("supplies", day, weekly_supplies + (i % 3) * 25000, vendor=["Metro Cash & Carry",
                    "Nandini Milk Parlour", "Krishna Vegetables"][i % 3], paid_by="upi", bill_number=f"INV-{4100 + i}")
            if i % 2 == 0:
                packaging = _round(monthly_sales * 3 // 200, 10000)
                expense("packaging", day + timedelta(days=1), packaging, round(packaging * 18 / 118),
                        vendor="PackRight Supplies", paid_by="upi")
            day, i = day + timedelta(days=7), i + 1
        expense("repairs", start + timedelta(days=11), 450000, 68644, vendor="Cool Air Services",
                note="Fridge compressor repair", paid_by="upi")
        expense("repairs", today - timedelta(days=3), 180000, vendor="Raju Electricals", note="Fan and switchboard",
                paid_by="cash")
        expense("marketing", start + timedelta(days=8), 300000, 45763, vendor="Print Hub", note="Flyers, 2000",
                paid_by="upi")
        expense("marketing", first_this_month + timedelta(days=2), 500000, vendor="Food blogger visit",
                note="Instagram reel and post", paid_by="upi")
        expense("admin", start + timedelta(days=2), 75000, vendor="CA office", note="GST filing", paid_by="bank")

        # Claims: one waiting for approval, one approved and not yet paid back.
        if staff:
            expense("supplies", today - timedelta(days=1), 48000, kind=Expense.Kind.CLAIM, paid_by="staff",
                    status=Expense.Status.PENDING, by=staff[0], note="Milk, 8 litres, shop ran out")
            expense("repairs", today - timedelta(days=6), 35000, kind=Expense.Kind.CLAIM, paid_by="staff",
                    by=staff[-1], note="Gas lighter and tap washer")
        # Petty cash from today's open drawer, if there is one.
        shift = CashShift.objects.filter(location=location, status="open").first()
        if shift:
            expense("supplies", today, 12000, kind=Expense.Kind.PETTY, paid_by="cash", shift=shift,
                    note="Lemons and coriander")

        for main, pct in (("repairs", 1), ("marketing", 8), ("packaging", 2)):
            Budget.objects.create(main=main, location=None, amount_paise=_round(monthly_sales * pct // 100, 10000))
        return count
