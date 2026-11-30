"""What the owner sees first: what needs them now (the feed), and the day's numbers (the dashboard).

Every item comes from data the business already records; nothing here guesses.
"""

from datetime import datetime, time, timedelta

from django.db.models import Count, F, Sum
from django.utils import timezone

from sales import reports

SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}


def _rupees(paise) -> str:
    return f"₹{(paise or 0) / 100:,.0f}"


def _scoped(qs, location_ids, field="location_id"):
    return qs if location_ids is None else qs.filter(**{f"{field}__in": location_ids})


def feed(perms, location_ids=None) -> list[dict]:
    from ai.models import Proposal
    from catalog.models import Item
    from customers.models import KhataEntry
    from people.models import LeaveRequest
    from people.services import day_board
    from resources.models import Resource
    from sales.models import CashShift, Order, Refund
    from tasks.models import Task

    now = timezone.now()
    today = timezone.localdate()
    out: list[dict] = []

    def add(kind, severity, title, detail="", href=None, action=None):
        out.append({"kind": kind, "severity": severity, "title": title, "detail": detail, "href": href,
                    "action": action})

    if {"sales.drawer.manage", "reports.sales.view"} & perms:
        since = now - timedelta(days=2)
        for s in _scoped(CashShift.objects.filter(status="closed", closed_at__gte=since).select_related("location"),
                         location_ids):
            if s.expected_paise is not None and s.counted_paise is not None and s.counted_paise < s.expected_paise - 100:
                add("cash_short", "high", f"Cash short by {_rupees(s.expected_paise - s.counted_paise)} at {s.location.name}",
                    f"Expected {_rupees(s.expected_paise)}, counted {_rupees(s.counted_paise)}.", "/app/reports?tab=money")
        for s in _scoped(CashShift.objects.filter(status="closed", closed_at__gte=since, counted_paise__isnull=True)
                         .select_related("location"), location_ids):
            add("drawer_not_counted", "medium", f"{s.location.name}'s drawer was closed without a count",
                f"Closed automatically at night with {_rupees(s.expected_paise)} expected. Count it now.",
                "/app/sell")
        start_today = timezone.make_aware(datetime.combine(today, time.min))
        for s in _scoped(CashShift.objects.filter(status="open", created_at__lt=start_today).select_related("location"),
                         location_ids):
            add("drawer_not_counted", "medium", f"{s.location.name}'s drawer wasn't counted at close",
                "Count the cash and close the drawer.", "/app/sell")
    if "sales.refund.approve" in perms:
        n = _scoped(Refund.objects.filter(status="requested"), location_ids, "order__location_id").count()
        if n:
            add("refunds", "medium", f"{n} refund{'s' if n > 1 else ''} waiting for you", "", "/app/orders")
    if "people.leave.approve" in perms:
        n = LeaveRequest.objects.filter(status="requested").count()
        if n:
            add("leave", "medium", f"{n} leave request{'s' if n > 1 else ''} to decide", "", "/app/attendance?tab=leave")
    if "people.attendance.view" in perms:
        board = day_board(today, location_ids)
        not_in = [p["name"] for p in board if p["status"] == "not_in"]
        late = [f"{p['name']} ({p['late_minutes']} min)" for p in board if p["status"] == "late"]
        if not_in:
            add("not_in", "high", f"{', '.join(not_in)} not in yet", "Their shift has started.", "/app/attendance?tab=today")
        if late:
            add("late", "medium", f"Late today: {', '.join(late)}", "", "/app/attendance?tab=today")
    if {"tasks.items.view", "tasks.items.view_own"} & perms:
        n = _scoped(Task.objects.filter(run_date=today, status="open", due_at__lt=now)
                    .exclude(kind__in=["cleanup", "system"]), location_ids).count()  # licences have their own line
        if n:
            add("checklists_overdue", "medium", f"{n} checklist{'s' if n > 1 else ''} overdue", "", "/app/todo")
    if "resources.status.view" in perms:
        waiting = [r for r in _scoped(Resource.objects.filter(status__in=["needs_cleaning", "cleaning"], is_active=True),
                                      location_ids)
                   if r.status_since + timedelta(minutes=r.cleanup_minutes) < now]
        if waiting:
            add("cleaning_overdue", "high", f"Waiting too long to be cleaned: {', '.join(r.name for r in waiting[:4])}",
                "The next customer can't use them yet.", "/app/floor-board")
    if "catalog.cost.view" in perms:
        n = Item.objects.filter(is_active=True, cost_paise__isnull=True).count()
        if n:
            add("cost_missing", "low", f"{n} item{'s have' if n > 1 else ' has'} no cost", "Add costs to see profit.",
                "/app/catalog")
    if "customers.records.view" in perms:
        owed = (KhataEntry.objects.values("customer_id").annotate(owed=Sum("amount_paise"), last=Count("id"))
                .filter(owed__gt=0))
        old = KhataEntry.objects.filter(kind="bill", created_at__lt=now - timedelta(days=30)) \
            .values_list("customer_id", flat=True).distinct()
        old_owed = sum(r["owed"] for r in owed if r["customer_id"] in set(old))
        if old_owed:
            add("udhaar_old", "medium", f"{_rupees(old_owed)} of udhaar is over 30 days old", "Time to collect.",
                "/app/customers")
    if "sales.orders.view" in perms:
        n = _scoped(Order.objects.filter(status="open", created_at__lt=now - timedelta(hours=2)), location_ids).count()
        if n:
            add("held_old", "low", f"{n} held bill{'s' if n > 1 else ''} older than 2 hours", "", "/app/orders")
    if "reports.sales.view" in perms:
        day = reports.day_summary(today, location_ids)
        gross = day["sales_paise"] + day["discount_paise"]
        if gross and day["discount_paise"] * 100 / gross > 10:
            add("discounts_high", "medium", f"Discounts are {day['discount_paise'] * 100 / gross:.0f}% of sales today",
                "Check who is giving them.", "/app/reports?tab=money")
    if "money.expenses.view" in perms:
        from money.services import over_budget, recurring_status

        for r in recurring_status(today, location_ids):
            if r["state"] == "overdue":
                late = (today - r["next_due"]).days
                add("bill_overdue", "high", f"{r['name']} ({_rupees(r['amount_paise'])}) is overdue",
                    f"It was due {late} day{'s' if late != 1 else ''} ago." +
                    (f" {r['overdue_count']} payments are behind." if r["overdue_count"] > 1 else ""),
                    "/app/money?tab=recurring")
            elif r["state"] == "due_soon":
                add("bill_due", "low", f"{r['name']} ({_rupees(r['amount_paise'])}) is due on "
                                       f"{r['next_due'].day} {r['next_due']:%b}", "", "/app/money?tab=recurring")
        for b in over_budget(today.year, today.month):
            add("over_budget", "medium", f"{b['label']} is over budget this month",
                f"Spent {_rupees(b['spent_paise'])} of {_rupees(b['budget_paise'])}.", "/app/money?tab=profit")
    if "inventory.stock.view" in perms:
        from inventory.services import levels, supplier_balances

        rows = levels(location_ids)
        out_of = [r["name"] for r in rows if r["state"] == "out"]
        low = [r["name"] for r in rows if r["state"] == "low"]
        if out_of:
            add("stock_out", "high", f"Out of stock: {', '.join(out_of[:4])}{'…' if len(out_of) > 4 else ''}",
                "Order now so nothing comes off the menu.", "/app/inventory?tab=reorder")
        from inventory.services import expiring

        soon = expiring(2, location_ids)
        if soon:
            add("stock_expiring", "medium", "Use first: " + ", ".join(f"{r['stock_item']} ({r['qty']:g} {r['unit']})"
                                                            for r in soon[:3]),
                "Expired or expiring within 2 days. Use it in today's specials, or record it as wastage.",
                "/app/inventory?tab=stock")
        if low:
            add("stock_low", "medium", f"Running low: {', '.join(low[:4])}{'…' if len(low) > 4 else ''}",
                "Vidhura has the order ready by supplier.", "/app/inventory?tab=reorder")
        for s in supplier_balances():
            if s["overdue_days"] > 0:
                add("supplier_due", "medium", f"Pay {s['name']} {_rupees(s['balance_paise'])}",
                    f"Due {s['overdue_days']} day{'s' if s['overdue_days'] != 1 else ''} ago.",
                    "/app/inventory?tab=suppliers")
    if {"floor.cameras.view", "floor.cameras.team"} & perms:
        from cctv.services import open_issues

        for i in open_issues(location_ids, perms=perms):
            if i["severity"] in ("high", "medium"):
                add("camera", i["severity"], f"{i['camera']}: {i['detail']}", "Seen on camera.", "/app/cameras")
    if {"customers.records.view", "reports.sales.view"} & perms:
        from feedback.models import Feedback

        for f in _scoped(Feedback.objects.filter(rating__lte=3, status="new",
                                                 created_at__gte=now - timedelta(days=2)), location_ids)[:3]:
            add("feedback", "high" if f.rating <= 2 else "medium",
                f"A {f.rating}-star visit" + (f": \"{f.comment[:80]}\"" if f.comment else ""),
                "Said privately after their bill. Reach out before it becomes a Google review.",
                "/app/loyalty?tab=feedback")
    if "money.expenses.approve" in perms:
        from money.models import Expense

        pending = _scoped(Expense.objects.filter(status="pending"), location_ids)
        n = pending.count()
        if n:
            total = pending.aggregate(s=Sum("amount_paise"))["s"] or 0
            add("claims", "medium", f"{n} expense{'s' if n > 1 else ''} to approve ({_rupees(total)})",
                "Staff are waiting to be paid back.", "/app/money?tab=approvals")
    if "ai.proposals.view" in perms:
        for p in Proposal.objects.filter(status="open").order_by("-impact_paise")[:5]:
            add("proposal", "medium" if p.impact_paise >= 100000 else "low", p.title,
                f"About {_rupees(p.impact_paise)} more a month. {p.summary}", "/app/ai#proposals",
                {"type": "apply_proposal", "id": str(p.id), "label": "Apply"})
    if {"tasks.items.view", "tasks.items.manage"} & perms:
        from tasks.models import TaskItem

        for i in _scoped(TaskItem.objects.filter(task__run_date=today, problem=True).select_related(
                "task", "task__location"), location_ids, field="task__location_id")[:4]:
            add("checklist_problem", "high" if i.critical else "medium", f"{i.task.title}: {i.text}",
                i.problem_note or "Marked as a problem on today's checklist.", "/app/todo")
        from tasks.services import missing_proof, proof_deadline
        from tenancy.models import Location

        outlets = _scoped(Location.objects.filter(is_active=True), location_ids, field="id").count()
        for task, n in missing_proof(today, location_ids, now)[:3]:
            by = timezone.localtime(proof_deadline(task)).strftime("%H:%M")
            add("proof_missing", "medium",
                f"Photo proof missing: {task.title}" + (f" at {task.location.name}" if outlets > 1 else ""),
                f"{n} photo{'s were' if n > 1 else ' was'} due by {by}. Only you or a manager can add {'them' if n > 1 else 'it'} now.",
                "/app/todo?tab=proof")
        waiting = _scoped(Task.objects.filter(kind="checklist", status="done", needs_signoff=True,
                                              signed_off_at__isnull=True, run_date__gte=today - timedelta(days=2)),
                          location_ids).count()
        if waiting and "tasks.items.manage" in perms:
            add("signoff", "low", f"{waiting} checklist{'s' if waiting > 1 else ''} to sign off",
                "Check the readings and photos, then sign off.", "/app/todo")
    if {"business.settings.view", "tasks.items.manage"} & perms:
        from compliance.services import feed_items

        for item in feed_items(location_ids, today):
            add(item["kind"], item["severity"], item["title"], item["detail"], item["href"])
    if "business.credits.view" in perms:
        from metering.models import CreditAccount

        account = CreditAccount.objects.first()
        left = (account.balance_milli // 1000) if account else 0
        if account is not None and left < 100:
            add("credits_low", "high" if left < 20 else "medium", f"Only {max(left, 0)} credits left",
                "AI answers, voice and WhatsApp messages use credits. Top up so nothing stops.",
                "/app/settings/credits")
    out.sort(key=lambda i: SEVERITY_RANK[i["severity"]])
    return out


def normal_by_hour(day, location_ids=None) -> list[int]:
    """The average sales per hour on the last four same weekdays that had sales."""
    rows = [reports.day_summary(day - timedelta(days=7 * k), location_ids)["by_hour"] for k in range(1, 5)]
    rows = [r for r in rows if sum(r)]
    if not rows:
        return [0] * 24
    return [round(sum(r[h] for r in rows) / len(rows)) for h in range(24)]


def dashboard(location_ids=None) -> dict:
    from sales.models import Order, OrderLine

    from .models import Target

    now = timezone.localtime()
    today = now.date()
    day = reports.day_summary(today, location_ids)
    normal = normal_by_hour(today, location_ids)
    normal_total = sum(normal)
    normal_so_far = sum(normal[: now.hour]) + normal[now.hour] * now.minute / 60
    so_far = day["sales_paise"]
    expected = None
    if normal_total:
        expected = round(so_far * normal_total / normal_so_far) if so_far and normal_so_far else normal_total
        expected = max(expected, so_far)

    targets = Target.objects.filter(kind="daily_sales")
    if location_ids is not None and len(location_ids) == 1:
        t = targets.filter(location_id=location_ids[0]).first()
        target = t.amount_paise if t else None
    else:
        whole = targets.filter(location__isnull=True).first()
        target = whole.amount_paise if whole else (sum(t.amount_paise for t in targets) or None)

    start = timezone.make_aware(datetime.combine(today, time.min))
    paid_today = Order.objects.filter(status="paid", paid_at__gte=start)
    open_orders = Order.objects.filter(status="open").select_related("resource").order_by("created_at")
    if location_ids is not None:
        paid_today, open_orders = paid_today.filter(location_id__in=location_ids), open_orders.filter(
            location_id__in=location_ids)
    categories = (OrderLine.objects.filter(order__in=paid_today).values(category=F("item__category__name"))
                  .annotate(revenue=Sum("total_paise"), units=Sum("qty")).order_by("-revenue")[:5])
    return {
        "today": day,
        "normal_by_hour": normal,
        "normal_day_sales_paise": normal_total or None,
        "expected_by_close_paise": expected,
        "target_paise": target,
        "target_progress_pct": round(so_far * 100 / target, 1) if target else None,
        "top_categories": [{"name": c["category"] or "Other", "revenue_paise": c["revenue"], "qty": float(c["units"])}
                           for c in categories],
        "open_orders": [{"id": str(o.id), "created_at": o.created_at, "total_paise": o.total_paise,
                         "customer_name": o.customer_name, "resource": o.resource.name if o.resource_id else ""}
                        for o in open_orders[:10]],
        "getting_started": getting_started(),
    }


def getting_started() -> list[dict]:
    from catalog.models import PriceChange
    from sales.models import Order, SalesSettings
    from tenancy.models import Device, Location, Membership

    loc = Location.objects.order_by("created_at").first()
    settings = SalesSettings.objects.first()
    from audit.models import AuditLog
    from integrations.models import GooglePlace
    from loyalty.models import Program

    menu_done = PriceChange.objects.exists() or AuditLog.objects.filter(action="catalog.imported").exists()
    steps = [
        ("menu", "Bring in your menu: a photo, a spreadsheet, or edit the starter", menu_done, "/app/catalog"),
        ("gst", "Add your GSTIN and address", bool(loc and loc.gstin and loc.address_line1), "/app/settings/locations"),
        ("upi", "Add your UPI ID for QR payments", bool(settings and settings.upi_vpa), "/app/settings/billing"),
        ("first_bill", "Make your first bill", Order.objects.filter(status="paid").exists(), "/app/sell"),
        ("team", "Add your team", Membership.objects.count() > 1, "/app/settings/team"),
        ("google", "Connect your Google listing to see reviews", GooglePlace.objects.exists(), "/app/loyalty?tab=reviews"),
        ("loyalty", "Turn on loyalty points", Program.objects.filter(is_active=True).exists(), "/app/loyalty"),
        ("map", "Set the shop's position for clock-in", bool(loc and loc.latitude is not None), "/app/settings/locations"),
        ("device", "Link a counter tablet", Device.objects.exists(), "/app/settings/devices"),
    ]
    return [{"key": k, "title": title, "done": done, "href": href} for k, title, done, href in steps]
