"""What the AI Manager can read. Each tool wraps a tested report function; money goes to the model in rupees,
already calculated, so the model quotes figures instead of computing them.
"""

from datetime import date, timedelta

from django.utils import timezone

from sales import reports

from . import analysis
from .models import Proposal


def _rupees(value):
    """Turn every *_paise field into *_rupees, recursively."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(k, str) and k.endswith("_paise") and isinstance(v, int | float):
                # Whole rupees read better in conversation; keep paise only on small amounts.
                out[k[:-6] + "_rupees"] = round(v / 100) if abs(v) >= 10000 else round(v / 100, 2)
            else:
                out[k] = _rupees(v)
        return out
    if isinstance(value, list):
        return [_rupees(v) for v in value]
    return value


def _date(args, key="date") -> date:
    raw = (args or {}).get(key)
    try:
        return date.fromisoformat(raw) if raw else timezone.localdate()
    except ValueError:
        return timezone.localdate()


def _month(args) -> tuple[int, int]:
    raw = (args or {}).get("month") or ""
    try:
        year, month = (int(x) for x in raw.split("-")[:2])
        date(year, month, 1)
        return year, month
    except ValueError:
        today = timezone.localdate()
        return today.year, today.month


_DATE = {"type": "object", "properties": {"date": {"type": "string", "description": "YYYY-MM-DD. Default: today."}}}
TREND_PERIODS = ("this_week", "last_week", "last_7_days", "this_month", "last_month", "last_30_days")
EXPENSE_PERIODS = ("today", "yesterday", *TREND_PERIODS)

TOOLS = [
    {"name": "sales_summary", "input_schema": _DATE,
     "description": "Sales for one day: total, number of bills, average bill, GST, discounts, payment methods, sales "
                    "by hour (index = hour 0-23), top items, the same weekday last week and a normal day's sales."},
    {"name": "menu", "input_schema": {"type": "object", "properties": {
        "category": {"type": "string", "description": "Only this category (optional)."}}},
     "description": "Everything this business sells right now: each item or service with its category, price, minutes (services) and whether it is sold out today. Use it before suggesting, recommending or offering alternatives, upsells or combos, and suggest only what is on it."},
    {"name": "item_profit", "input_schema": {"type": "object", "properties": {
        "days": {"type": "integer", "description": "Look-back window in days. Default 30."}}},
     "description": "Profit per item or service over recent days: units sold, revenue before GST, cost, margin and "
                    "margin %, and a class: star (popular and profitable), plowhorse (popular, low margin), puzzle "
                    "(profitable, rarely sold), dog (neither). Also lists items with no cost entered."},
    {"name": "customers_overview", "input_schema": {"type": "object", "properties": {}},
     "description": "Customer segments (new, regular, occasional, slipping, lapsed), birthdays this week, regulars "
                    "due back, and udhaar (store credit) outstanding with the biggest balances."},
    {"name": "money_check", "input_schema": _DATE,
     "description": "Discounts per staff member, cancelled bills, refunds and cash drawer differences for a day."},
    {"name": "floor_and_checklists", "input_schema": _DATE,
     "description": "Checklists done, open and overdue, and today's proof photos per checklist (on time, late, "
                    "added later, missing, still to come); cleaning between customers: done, waiting, average "
                    "minutes, and how often a manager skipped cleaning; tables (or chairs, rooms) right now by floor: "
                    "guests seated, free, minutes seated, open bills, and which wait to be cleaned (by name, for how "
                    "long; say them when asked what needs cleaning). Use for 'any proof photos missing?', 'are the "
                    "checklists done?', 'how are the tables?', 'which tables need cleaning?'."},
    {"name": "team_today", "input_schema": _DATE,
     "description": "Attendance for a day: who is in, late (minutes), not in yet after their shift started, out, on leave or absent, with hours worked."},
    {"name": "gst_summary", "input_schema": {"type": "object", "properties": {
        "start": {"type": "string", "description": "YYYY-MM-DD"}, "end": {"type": "string", "description": "YYYY-MM-DD"}}},
     "description": "GST collected between two dates: CGST, SGST, IGST, and taxable value by rate and HSN/SAC code."},
    {"name": "profit_and_loss", "input_schema": {"type": "object", "properties": {
        "month": {"type": "string", "description": "YYYY-MM. Default: this month."},
        "months": {"type": "integer", "description": "How many months up to `month`, for a trend. Default 1, max 12."}}},
     "description": "The real profit for a month after all expenses: sales, cost of goods (from item costs, with how "
                    "much of sales has a cost entered), gross profit, each expense group (rent, salaries, utilities, "
                    "supplies, packaging, repairs, marketing, admin) against its budget, net profit and margin, fixed "
                    "costs per month and the sales needed to break even."},
    {"name": "expenses_overview", "input_schema": {"type": "object", "properties": {
        "month": {"type": "string", "description": "YYYY-MM. Default: this month."},
        "period": {"type": "string", "enum": list(EXPENSE_PERIODS),
                   "description": "Instead of a month: today, yesterday, this_week, last_week, last_7_days, "
                                  "this_month or last_month"},
        "start": {"type": "string", "description": "YYYY-MM-DD, for any other range of days"},
        "end": {"type": "string", "description": "YYYY-MM-DD (today if left out)"}}},
     # Budgets ride on this tool: "how much of my marketing budget is left?" is expenses_overview's budgets list.
     "description": "Spending for a month, or for a period of days (today, this week, last week, a date range): "
                    "total, GST input credit, by group, the biggest vendors, petty cash taken from the drawer, the "
                    "latest expenses (for a period), claims waiting for approval or to be paid back, and regular bills "
                    "(rent, electricity, salaries) that are overdue or due soon. For 'what did we spend this week?' "
                    "pass period this_week. Also this month's budgets: each group's monthly budget, spent, left and "
                    "whether it is over (marketing includes campaigns that went out); use it for 'how much of my "
                    "marketing budget is left?' and say each budget's line. To set or change a budget ('set the "
                    "marketing budget to ₹5,000 a month') use find_operations for money_budgets_update."},
    {"name": "stock_status", "input_schema": {"type": "object", "properties": {}},
     "description": "Stock: items out of stock or running low with days left and how much to reorder, stock "
                    "value, wastage in the last 7 days, purchase prices that went up, what is owed to suppliers "
                    "(and if overdue), and orders to place by supplier."},
    {"name": "loyalty_overview", "input_schema": {"type": "object", "properties": {
        "days": {"type": "integer", "description": "Look-back window. Default 30."}}},
     "description": "The loyalty programme: rules, members, points outstanding and what they are worth, points "
                    "earned and used recently, members' share of sales and their average bill against everyone's, "
                    "and the top members."},
    {"name": "marketing_overview", "input_schema": {"type": "object", "properties": {}},
     "description": "Marketing: recent WhatsApp campaigns and influencer collaborations with visits, sales, "
                    "cost and return (for creators also views, reach, engagement %, cost per 1,000 views and "
                    "cost per visit); how many customers said yes to offers, by audience (regulars, slipping, "
                    "lapsed, birthdays, big spenders, loyalty members)."},
    {"name": "camera_checks", "input_schema": {"type": "object", "properties": {
        "include_test": {"type": "boolean", "description": "Also test feeds (demo footage). Only when the person "
                                                           "asks to include test or demo feeds. Default false."}}},
     "description": "What the shop's cameras saw: each camera's latest check (people, queue, tables needing "
                    "cleaning, hygiene or safety issues), tables updated today, open issues, and today's hygiene "
                    "and dress-code alerts (no gloves, not in uniform, hair not covered, no mask, jewellery) by "
                    "rule with the latest ones. Use it for 'any hygiene alerts today?' or 'show camera alerts'. "
                    "Real cameras only unless include_test."},
    {"name": "customer_feedback", "input_schema": {"type": "object", "properties": {
        "days": {"type": "integer", "description": "Look-back window. Default 30."}}},
     "description": "What customers said through the 'Rate your visit' link on their bill: responses, average "
                    "stars, share happy, how many went on to post on Google, unhappy visits still to fix, and "
                    "recent comments."},
    {"name": "google_reviews", "input_schema": {"type": "object", "properties": {}},
     "description": "The business's Google rating, how it changed since the last check, how many ratings, and "
                    "the latest reviews with their stars and text. Use it for what customers say online, to "
                    "suggest replies, or to find what to fix."},
    {"name": "needs_attention", "input_schema": {"type": "object", "properties": {}},
     "description": "What needs the owner now: cash short, staff not in or late, tables waiting to be cleaned, "
                    "overdue checklists, refunds and leave to approve, old udhaar, held bills, high discounts, "
                    "items without a cost, overdue regular bills, expense claims to approve, spending over budget, "
                    "and open proposals."},
    {"name": "audit_check", "input_schema": {"type": "object", "properties": {
        "days": {"type": "integer", "description": "How many days back (default 7)"}}},
     "description": "Who did risky things and how often: bills cancelled, refunds, big discounts, price changes, "
                    "stock adjusted, cleaning skipped, cash short; and anything unusual today (someone doing it "
                    "far more than usual). Use for trust, theft or 'what did my staff do' questions."},
    {"name": "sales_trend", "input_schema": {"type": "object", "properties": {
        "period": {"type": "string", "enum": list(TREND_PERIODS), "description": "Default last_7_days"},
        "start": {"type": "string", "description": "YYYY-MM-DD, for any other range"},
        "end": {"type": "string", "description": "YYYY-MM-DD"}}},
     "description": "Sales over a range of days, day by day: total, bills, average bill, average day, the best day, "
                    "and the same number of days just before to compare (this week vs last week, this month vs last "
                    "month). For 'how did this week go', 'sales this month by day', 'compare with last week'."},
    {"name": "ai_credits", "input_schema": {"type": "object", "properties": {}},
     "description": "Vidhura's AI credits: how many are left, the monthly allowance, how many were used this month "
                    "(and what that is worth in rupees) and on what (voice, chat, photos)."},
    {"name": "open_proposals", "input_schema": {"type": "object", "properties": {}},
     "description": "Proposals waiting for the owner's approval, with their expected monthly gain."},
    {"name": "find_opportunities", "input_schema": {"type": "object", "properties": {}},
     "description": "Look for ways to make more profit or bring customers back, and create proposals the owner can "
                    "approve with one tap. Use when the owner asks what to do, for ideas, or how to grow."},
]


def _trend_range(args: dict) -> tuple[date, date, str]:
    today = timezone.localdate()
    period = args.get("period") if args.get("period") in TREND_PERIODS else ""
    try:
        if args.get("start"):
            start = date.fromisoformat(str(args["start"]))
            end = date.fromisoformat(str(args["end"])) if args.get("end") else today
            return min(start, end), min(max(start, end), today), "custom"
    except ValueError:
        pass
    if period == "this_week":
        return today - timedelta(days=today.weekday()), today, period
    if period == "last_week":
        end = today - timedelta(days=today.weekday() + 1)
        return end - timedelta(days=6), end, period
    if period == "this_month":
        return today.replace(day=1), today, period
    if period == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end, period
    if period == "last_30_days":
        return today - timedelta(days=29), today, period
    return today - timedelta(days=6), today, "last_7_days"


def _expenses_between(args: dict, location_ids=None) -> dict:
    """Spending over a run of days ("this week", "yesterday", 1-15 Nov), with the claims and bills due as for a month."""
    from django.db.models import Count, Sum

    from money.models import Expense
    from money.services import MAIN_LABELS, expenses_overview

    today = timezone.localdate()
    period = args.get("period")
    if not args.get("start") and period in ("today", "yesterday"):
        start = end = today - timedelta(days=1 if period == "yesterday" else 0)
    else:
        start, end, period = _trend_range(args)
    start = max(start, end - timedelta(days=366))
    qs = Expense.objects.filter(spent_on__gte=start, spent_on__lte=end, status=Expense.Status.APPROVED)
    if location_ids is not None:
        qs = qs.filter(location_id__in=location_ids)
    totals = qs.aggregate(total=Sum("amount_paise"), gst=Sum("gst_paise"), n=Count("id"))
    groups = [{"group": MAIN_LABELS.get(r["category__main"], r["category__main"] or "Other"),
               "amount_paise": int(r["s"]), "count": r["n"]}
              for r in qs.values("category__main").annotate(s=Sum("amount_paise"), n=Count("id")).order_by("-s")]
    vendors = [{"vendor": r["vendor"], "amount_paise": int(r["s"]), "count": r["n"]}
               for r in qs.exclude(vendor="").values("vendor").annotate(s=Sum("amount_paise"), n=Count("id"))
               .order_by("-s")[:5]]
    petty = qs.filter(kind=Expense.Kind.PETTY).aggregate(s=Sum("amount_paise"), n=Count("id"))
    latest = [{"date": e.spent_on.isoformat(), "vendor": e.vendor, "note": e.note[:60],
               "category": e.category.name if e.category_id else "", "amount_paise": e.amount_paise}
              for e in qs.select_related("category").order_by("-spent_on", "-created_at")[:8]]
    month = expenses_overview(end.year, end.month, location_ids)  # claims and regular bills are as of now
    return {"period": period, "start": start.isoformat(), "end": end.isoformat(), "expenses": totals["n"],
            "total_paise": int(totals["total"] or 0), "gst_input_credit_paise": int(totals["gst"] or 0),
            "by_group": groups, "top_vendors": vendors, "petty_cash_paise": int(petty["s"] or 0),
            "petty_cash_count": petty["n"], "latest": latest,
            **{k: month[k] for k in ("waiting_for_approval", "claims_to_pay_back", "regular_bills_due")}}


def _sales_trend(args: dict, location_ids=None) -> dict:
    """Sales day by day over a range, and the same number of days just before it, to compare."""
    start, end, period = _trend_range(args)
    start = max(start, end - timedelta(days=91))  # at most about three months of days
    days = (end - start).days + 1
    now = reports.sales_by_day(start, end, location_ids)
    before_end = start - timedelta(days=1)
    before = reports.sales_by_day(before_end - timedelta(days=days - 1), before_end, location_ids)
    change = round((now["sales_paise"] - before["sales_paise"]) * 100 / before["sales_paise"]) if before["sales_paise"] else None
    return {"period": period, "start": now["start"], "end": now["end"], "days_count": days,
            "days": [{"date": d["date"], "weekday": d["weekday"], "bills": d["bills"], "sales_paise": d["sales_paise"]}
                     for d in now["days"]],
            "sales_paise": now["sales_paise"], "bills": now["bills"], "average_bill_paise": now["average_bill_paise"],
            "average_day_paise": now["average_day_paise"], "best_day": now["best_day"],
            "before": {"start": before["start"], "end": before["end"], "sales_paise": before["sales_paise"],
                       "bills": before["bills"]},
            "change_pct": change, "today_not_over": end == timezone.localdate()}


def _ai_credits() -> dict:
    """AI credits: left, the month's allowance and use, and what used them (and what that use is worth)."""
    from metering import credits

    s = credits.summary()
    used_milli = int(round(float(s["used_this_month"]) * 1000))
    # Whole credits: the voice says "5,210 credits", not "5,209.985".
    return {"balance": round(float(s["balance"])), "monthly_allowance": round(float(s["monthly_allowance"])),
            "used_this_month": round(float(s["used_this_month"])), "used_value_paise": credits.value_paise(used_milli),
            "low_balance": bool(s["low_balance"]),
            "by_feature": [{"use": f["label"], "credits": round(float(f["credits"]))}
                           for f in sorted(s["by_feature"], key=lambda f: -float(f["credits"]))[:6]]}


def _last_closes(location_ids=None) -> list[dict]:
    """Drawer closes, newest first: every close of the last two days (the ones Home checks for "Cash short ₹50 at
    Indiranagar"), else each outlet's latest; with expected, counted, the difference, who closed it and when."""
    from datetime import timedelta as _td

    from sales.models import CashShift

    closes = CashShift.objects.filter(closed_at__isnull=False).select_related("location", "closed_by__user")
    if location_ids is not None:
        closes = closes.filter(location_id__in=location_ids)
    recent = list(closes.filter(closed_at__gte=timezone.now() - _td(days=2)).order_by("-closed_at")[:10])
    if not recent:
        latest: dict = {}
        for s in closes.order_by("-closed_at")[:50]:
            latest.setdefault(s.location_id, s)
        recent = list(latest.values())
    out = []
    for s in recent:
        diff = (s.counted_paise - (s.expected_paise or 0)) if s.counted_paise is not None else None
        out.append({"outlet": s.location.name, "closed_at": timezone.localtime(s.closed_at).strftime("%d %b %H:%M"),
                    "closed_by": (s.closed_by.user.name if s.closed_by_id and s.closed_by.user else "") or "Unknown",
                    "expected_paise": s.expected_paise, "counted_paise": s.counted_paise, "difference_paise": diff,
                    "short": diff is not None and diff < -100, "note": s.note})
    return out


def _regulars_by_name() -> dict:
    """Who, by name: regulars slipping away or lapsed (most valuable first), and birthdays this week, with their last
    visit and usual spend, so "which regulars haven't come back?" gets names."""
    from customers import services as cs
    from customers.models import Customer

    today = timezone.localdate()

    def brief(c) -> dict:
        return {"name": c.name or "Unnamed", "visits": c.visits,
                "last_visit": timezone.localtime(c.last_visit_at).date().isoformat() if c.last_visit_at else None,
                "days_since": (today - timezone.localtime(c.last_visit_at).date()).days if c.last_visit_at else None,
                "usual_spend_paise": round(c.spend_paise / c.visits) if c.visits else 0}

    away, birthdays = [], []
    for c in Customer.objects.filter(visits__gt=0).order_by("-spend_paise")[:400]:
        if cs.segment(c, today) in ("slipping", "lapsed") and c.visits >= 2:
            away.append(c)
        if "birthday_week" in cs.flags(c, today):
            birthdays.append(c)
    return {"regulars_not_back": [{**brief(c), "segment": cs.segment(c, today)} for c in away[:8]],
            "birthdays_this_week_names": [brief(c) for c in birthdays[:8]]}


def _proof_photos(day, location_ids=None) -> dict:
    """The day's proof photos per checklist (on time, late, added later, missing, waiting), as the Tasks proof view
    counts them, without the photos themselves."""
    from tasks.models import Task
    from tasks.services import proof_day

    tasks = (Task.objects.filter(run_date=day).exclude(kind=Task.Kind.CLEANUP).select_related("location")
             .prefetch_related("items").order_by("due_at", "title"))
    if location_ids is not None:
        tasks = tasks.filter(location_id__in=location_ids)
    day_proof = proof_day(tasks)
    lists = []
    for t in day_proof["tasks"]:
        counts = dict.fromkeys(day_proof["totals"], 0)
        for item in t["items"]:
            counts[item["state"]] += 1
        lists.append({"list": t["title"], "outlet": t["location_name"],
                      "photos_by": timezone.localtime(t["proof_by"]).strftime("%H:%M") if t["proof_by"] else None,
                      **counts})
    return {"totals": day_proof["totals"], "lists": lists[:12]}


def _lists_today(day, location_ids=None) -> list[dict]:
    """Each of the day's checklists and tasks (not cleanups): steps done of all, due time, overdue, who it is for, and
    proof photos missing. Overdue first, then still open by due time, then done."""
    from tasks.models import Task
    from tasks.services import photo_state

    now = timezone.now()
    tasks = (Task.objects.filter(run_date=day).exclude(kind=Task.Kind.CLEANUP)
             .exclude(status=Task.Status.SKIPPED)
             .select_related("location", "assignee_role", "assignee_member__user").prefetch_related("items"))
    if location_ids is not None:
        tasks = tasks.filter(location_id__in=location_ids)
    rows = []
    for t in tasks:
        items = list(t.items.all())
        states = [photo_state(t, i, now) for i in items if i.photo_required or i.photo]
        member = t.assignee_member.user.name if t.assignee_member_id and t.assignee_member.user_id else ""
        overdue = t.status == Task.Status.OPEN and t.due_at is not None and t.due_at < now
        # Added or finished in the last few minutes ("add a task", "mark it done"): shown first, so it is seen.
        recent = (now - t.created_at).total_seconds() < 900 or bool(t.done_at and (now - t.done_at).total_seconds() < 900)
        rows.append({"list": t.title, "outlet": t.location.name, "kind": t.kind, "done": t.status == Task.Status.DONE,
                     "just_changed": recent,
                     "steps_done": sum(1 for i in items if i.done), "steps": len(items),
                     "due": timezone.localtime(t.due_at).strftime("%H:%M") if t.due_at else None, "overdue": overdue,
                     "for": member or (t.assignee_role.name if t.assignee_role_id else ""),
                     "photos_missing": states.count("missing"), "photos_waiting": states.count("waiting"),
                     "created_at": t.created_at.isoformat()})
    rows.sort(key=lambda r: (not r["just_changed"], r["done"], not r["overdue"], r["due"] or "99:99", r["list"]))
    return rows[:14]


def _proposal_brief(p: Proposal) -> dict:
    return {"title": p.title, "summary": p.summary, "expected_gain_per_month_paise": p.impact_paise, "kind": p.kind}


def run(name: str, args: dict, *, tenant, location_ids=None, perms=frozenset()) -> dict:
    if name == "sales_summary":
        data = reports.day_summary(_date(args), location_ids)
        # These two hold paise without a *_paise name, so the voice read ₹220 as ₹22,000: name them in rupees.
        data = {**data, "by_method_rupees": {k: round((v or 0) / 100) for k, v in (data.pop("by_method", None) or {}).items()},
                "by_hour_rupees": [round((v or 0) / 100) for v in (data.pop("by_hour", None) or [])]}
    elif name == "menu":
        from catalog.models import Item

        today = timezone.localdate()
        qs = Item.objects.filter(is_active=True).select_related("category").order_by("category__name", "name")
        if cat := str((args or {}).get("category") or "").strip():
            qs = qs.filter(category__name__icontains=cat)
        rows = [{"name": i.name, "category": i.category.name if i.category_id else "", "kind": i.kind,
                 "price_paise": i.price_paise, "minutes": i.duration_min, "sold_out_today": i.sold_out_on == today}
                for i in qs[:150]]
        data = {"items": rows, "count": len(rows)}
    elif name == "item_profit":
        data = reports.item_performance(int((args or {}).get("days") or 30), location_ids)
    elif name == "customers_overview":
        data = {**reports.customers_overview(), **_regulars_by_name()}
    elif name == "money_check":
        data = {**reports.money_check(_date(args), location_ids), "drawer_closes": _last_closes(location_ids)}
    elif name == "floor_and_checklists":
        data = reports.floor_and_checklists(_date(args), location_ids)
        from resources.models import Floor, Resource
        from resources.services import board

        tables, floors = Resource.objects.filter(is_active=True), Floor.objects.filter(is_active=True)
        if location_ids is not None:
            tables, floors = tables.filter(location_id__in=location_ids), floors.filter(location_id__in=location_ids)
        now = board(tables, list(floors))
        from tasks.services import score as checklist_score

        data["checklist_score_7_days"] = checklist_score(7, location_ids)
        data["proof_photos"] = _proof_photos(_date(args), location_ids)
        data["lists_today"] = _lists_today(_date(args), location_ids)
        from tenancy.templates import vocabulary_for

        # An unnamed floor goes by the business's own word for its places ("Chairs & rooms" in a salon).
        places = (vocabulary_for(tenant).get("resources") if tenant is not None else "") or "Tables"
        data["tables_now"] = {"guests": now["guests"], "seats": now["seats"], "free": now["free"],
                              "in_use": now["in_use"], "floors": [
            {"floor": f["name"] or places, "guests": f["guests"], "free": f["free"],
             "open_bills_paise": f["open_bills_paise"],
             "seated": [{"table": t["name"], "guests": t["guests"], "minutes": t["seated_minutes"],
                         "bill_paise": (t["bill"] or {}).get("total_paise", 0)}
                        for t in f["tables"] if t["status"] == "in_use" and not t["joined_to"]],
             # Waiting to be cleaned, by name ("Chair 2", "Table 5"), and for how long.
             "waiting_to_clean": [{"table": t["name"], "minutes": t["seconds_in_status"] // 60,
                                   "overdue": t["cleaning_overdue"]}
                                  for t in f["tables"] if t["status"] in ("needs_cleaning", "cleaning")]}
            for f in now["floors"]]}
        # Also all together, up front (a long result is read from the top): what waits to be cleaned right now.
        waiting = [{**w, "floor": f["floor"]} for f in data["tables_now"]["floors"] for w in f["waiting_to_clean"]]
        spans = ", ".join(f"{w['table']} ({w['minutes'] // 60}h {w['minutes'] % 60}m)" if w["minutes"] >= 60
                          else f"{w['table']} ({w['minutes']} min)" for w in waiting[:4])
        # Free by name too, so "which tables are free and which need cleaning?" is answered in full, both parts.
        free_names = [t["name"] for f in now["floors"] for t in f["tables"] if t["status"] == "ready"
                      and not t.get("joined_to")]
        free_said = ", ".join(free_names[:6]) + (f" and {len(free_names) - 6} more" if len(free_names) > 6 else "")
        headline = (f"Free now: {data['tables_now']['free']}" + (f" ({free_said})" if free_said else "") + ". "
                    + (f"Waiting to be cleaned: {spans}." if waiting else "Nothing is waiting to be cleaned."))
        data = {"headline": headline, "say": "When asked about free tables and cleaning together, answer both.",
                "date": data["date"], "waiting_to_clean_now": waiting, "free_now": data["tables_now"]["free"],
                "free_tables": free_names[:12], **{k: v for k, v in data.items() if k != "date"}}
    elif name == "team_today":
        from people.services import day_board

        rows = day_board(_date(args), location_ids)
        counts: dict = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        data = {"counts": counts, "people": [{k: r[k] for k in ("name", "role", "status", "shift", "first_in", "late_minutes", "minutes_worked")} for r in rows]}
    elif name == "gst_summary":
        end = _date(args, "end")
        start = _date(args, "start") if (args or {}).get("start") else end.replace(day=1)
        data = reports.gst_summary(start, end, location_ids)
    elif name == "profit_and_loss":
        if "money.profit.view" not in perms:
            return {"error": "This person's role can't see profit."}
        from money.services import profit_and_loss

        year, month = _month(args)
        count = max(1, min(12, int((args or {}).get("months") or 1)))
        rows = []
        for _ in range(count):
            rows.append(profit_and_loss(year, month, location_ids))
            year, month = (year - 1, 12) if month == 1 else (year, month - 1)
        data = {"months": list(reversed(rows))}
    elif name == "expenses_overview":
        if "money.expenses.view" not in perms:
            return {"error": "This person's role can't see expenses."}
        from money.services import expenses_overview

        if (args or {}).get("start") or (args or {}).get("period") in EXPENSE_PERIODS:
            data = _expenses_between(args, location_ids)
        else:
            data = expenses_overview(*_month(args), location_ids)
        from money.services import budgets_overview

        # This month's budgets: spent, left and over, per group (marketing includes campaigns that went out).
        data = {**data, "budgets": budgets_overview()}
    elif name == "stock_status":
        if "inventory.stock.view" not in perms:
            return {"error": "This person's role can't see stock."}
        from inventory.services import stock_overview

        data = stock_overview(location_ids)
    elif name == "loyalty_overview":
        from loyalty.services import overview

        data = overview(int((args or {}).get("days") or 30))
    elif name == "marketing_overview":
        from marketing import studio
        from marketing.models import Campaign, Influencer

        data = {"campaigns": [{"name": c.name, "sent": c.sent_count, **studio.campaign_results(c)}
                              for c in Campaign.objects.filter(status="sent").order_by("-sent_at")[:8]],
                "influencers": [{"name": i.name, "handle": i.handle, "platform": i.platform, "followers": i.followers,
                                 "posted_on": str(i.posted_on or ""), "fee_paise": i.fee_paise,
                                 **studio.influencer_results(i)} for i in Influencer.objects.all()[:8]],
                "audiences": studio.audiences()}
        from ads.services import overview as ads_overview

        ads = ads_overview()
        data["ads_this_month"] = {"live": ads["live"], "waiting_for_approval": ads["pending"],
                                  "views": ads["views_month"], "partner_earnings_paise": ads["earned_month_paise"],
                                  "ads": [{k: a[k] for k in ("title", "advertiser", "kind", "status", "views_month",
                                                            "earned_month_paise")} for a in ads["ads"][:8]]}
    elif name == "camera_checks":
        if not {"floor.cameras.view", "floor.cameras.team"} & set(perms):
            return {"error": "This person's role can't see the cameras."}
        from cctv.services import overview as camera_overview

        data = camera_overview(location_ids, set(perms), "include" if (args or {}).get("include_test") else "exclude")
    elif name == "customer_feedback":
        from feedback.services import summary as feedback_summary

        data = feedback_summary(int((args or {}).get("days") or 30), location_ids)
    elif name == "google_reviews":
        from integrations.services import summary

        places = summary(location_ids)
        data = {"places": places} if places else {"note": "No location is linked to Google yet (Settings → Locations)."}
    elif name == "needs_attention":
        from home.services import feed

        data = {"items": [{k: i[k] for k in ("severity", "title", "detail")} for i in feed(set(perms), location_ids)]}
    elif name == "audit_check":
        if "audit.log.view" not in perms:
            return {"error": "This person's role can't see the audit log."}
        from audit.insights import summary as audit_summary

        data = audit_summary(int((args or {}).get("days") or 7))
    elif name == "sales_trend":
        data = _sales_trend(args or {}, location_ids)
    elif name == "ai_credits":
        if "business.credits.view" not in perms:
            return {"error": "This person's role can't see AI credits."}
        data = _ai_credits()
    elif name == "open_proposals":
        data = {"proposals": [_proposal_brief(p) for p in Proposal.objects.filter(status=Proposal.Status.OPEN)]}
    elif name == "find_opportunities":
        analysis.find_opportunities(tenant, location_ids)
        data = {"proposals": [_proposal_brief(p) for p in Proposal.objects.filter(status=Proposal.Status.OPEN)]}
    else:
        return {"error": f"Unknown tool {name}"}
    return _rupees(data)
