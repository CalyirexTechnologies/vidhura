"""Business numbers. These tested functions are the only source of figures for screens, digests and the AI Manager.

A sale counts on the local day it was paid. Voided bills drop out; approved refunds are subtracted.
"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, F, Q, Sum
from django.db.models.functions import ExtractHour, TruncDate
from django.utils import timezone

from .models import CashShift, Order, OrderLine, Payment, Refund


def _day_range(day: date):
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(day, time.min), tz)
    return start, start + timedelta(days=1)


def _paid(location_ids=None):
    qs = Order.objects.filter(status=Order.Status.PAID)
    return qs.filter(location_id__in=location_ids) if location_ids is not None else qs


def guests(orders) -> dict:
    """People who came, from the guest count taken at billing, and what each spent (on bills that have one)."""
    agg = orders.filter(covers__isnull=False).aggregate(people=Sum("covers"), bills=Count("id"),
                                                        sales=Sum("total_paise"))
    people = agg["people"] or 0
    return {"guests": people, "guest_bills": agg["bills"] or 0,
            "per_guest_paise": round((agg["sales"] or 0) / people) if people else None}


def _sales_on(day: date, location_ids=None) -> dict:
    start, end = _day_range(day)
    agg = _paid(location_ids).filter(paid_at__gte=start, paid_at__lt=end).aggregate(
        bills=Count("id"), sales=Sum("total_paise"), refunded=Sum("refunded_paise"))
    return {"bills": agg["bills"] or 0, "sales_paise": (agg["sales"] or 0) - (agg["refunded"] or 0)}


def day_summary(day: date | None = None, location_ids=None) -> dict:
    day = day or timezone.localdate()
    start, end = _day_range(day)
    orders = _paid(location_ids).filter(paid_at__gte=start, paid_at__lt=end)
    agg = orders.aggregate(bills=Count("id"), sales=Sum("total_paise"), net=Sum("taxable_paise"),
                           cgst=Sum("cgst_paise"), sgst=Sum("sgst_paise"), igst=Sum("igst_paise"),
                           discount=Sum("discount_paise"), refunded=Sum("refunded_paise"))
    bills = agg["bills"] or 0
    sales = (agg["sales"] or 0) - (agg["refunded"] or 0)
    by_method = {row["method"]: row["s"] for row in Payment.objects.filter(order__in=orders)
                 .values("method").annotate(s=Sum("amount_paise"))}
    by_hour = [0] * 24
    for row in orders.annotate(h=ExtractHour("paid_at", tzinfo=timezone.get_current_timezone())).values("h") \
            .annotate(s=Sum("total_paise")):
        by_hour[row["h"]] = row["s"]
    top = (OrderLine.objects.filter(order__in=orders).values("item_id", "name")
           .annotate(qty=Sum("qty"), revenue=Sum("total_paise")).order_by("-revenue")[:5])
    voids = Order.objects.filter(status=Order.Status.VOID, voided_at__gte=start, voided_at__lt=end)
    if location_ids is not None:
        voids = voids.filter(location_id__in=location_ids)
    last_week = _sales_on(day - timedelta(days=7), location_ids)
    now = timezone.localtime()
    same_time = None
    if day == now.date():  # today so far vs the same weekday last week up to this time
        lw_start, _ = _day_range(day - timedelta(days=7))
        lw = _paid(location_ids).filter(paid_at__gte=lw_start, paid_at__lt=lw_start + (now - start)).aggregate(
            bills=Count("id"), sales=Sum("total_paise"), refunded=Sum("refunded_paise"))
        same_time = {"bills": lw["bills"] or 0, "sales_paise": (lw["sales"] or 0) - (lw["refunded"] or 0)}
    normal = [_sales_on(day - timedelta(days=7 * k), location_ids)["sales_paise"] for k in range(1, 5)]
    normal_days = [v for v in normal if v > 0]
    return {
        "date": day.isoformat(),
        "bills": bills,
        "sales_paise": sales,
        "net_sales_paise": agg["net"] or 0,
        "gst_paise": (agg["cgst"] or 0) + (agg["sgst"] or 0) + (agg["igst"] or 0),
        "discount_paise": agg["discount"] or 0,
        "refunded_paise": agg["refunded"] or 0,
        "average_bill_paise": round(sales / bills) if bills else 0,
        "voided_bills": voids.count(),
        **guests(orders),
        "by_method": by_method,
        "by_hour": by_hour,
        "top_items": [{"name": r["name"], "qty": float(r["qty"]), "revenue_paise": r["revenue"]} for r in top],
        "same_day_last_week": last_week,
        "same_time_last_week": same_time,
        "normal_day_sales_paise": round(sum(normal_days) / len(normal_days)) if normal_days else None,
    }


def _commission_by_item(start, location_ids=None) -> dict:
    """Commission owed on each item's lines since start: the staff member's % of the line value."""
    from people.models import PayProfile

    rates = {p.membership_id: p.commission_pct for p in PayProfile.objects.exclude(commission_pct=0)}
    if not rates:
        return {}
    out: dict = defaultdict(int)
    for r in (OrderLine.objects.filter(order__in=_paid(location_ids).filter(paid_at__gte=start), staff_id__in=rates)
              .values("item_id", "staff_id").annotate(value=Sum("taxable_paise"))):
        out[r["item_id"]] += int(Decimal(r["value"] or 0) * rates[r["staff_id"]] / 100)
    return out


def item_performance(days: int = 30, location_ids=None, today: date | None = None) -> dict:
    """Profit per item and service, and which are popular vs profitable (menu engineering)."""
    today = today or timezone.localdate()
    start, _ = _day_range(today - timedelta(days=days - 1))
    lines = (OrderLine.objects.filter(order__in=_paid(location_ids).filter(paid_at__gte=start))
             .values("item_id", "name").annotate(
                 units=Sum("qty"), revenue=Sum("taxable_paise"), sales=Sum("total_paise"), costed=Count("unit_cost_paise"),
                 cost=Sum(F("unit_cost_paise") * F("qty"), output_field=DecimalField(max_digits=18, decimal_places=3))))
    commission = _commission_by_item(start, location_ids)
    rows, no_cost = [], []
    for r in lines:
        qty = Decimal(r["units"] or 0)
        if not r["costed"]:
            no_cost.append({"name": r["name"], "qty": float(qty), "revenue_paise": r["revenue"] or 0})
            continue
        revenue, cost = int(r["revenue"] or 0), int(r["cost"] or 0)
        paid_out = commission.get(r["item_id"], 0)
        margin = revenue - cost - paid_out
        rows.append({"item_id": str(r["item_id"]) if r["item_id"] else None, "name": r["name"], "qty": float(qty),
                     "sales_paise": int(r["sales"] or 0), "revenue_paise": revenue, "cost_paise": cost,
                     "commission_paise": paid_out,
                     "margin_paise": margin, "margin_pct": round(margin * 100 / revenue, 1) if revenue else None,
                     "margin_per_unit_paise": round(margin / float(qty)) if qty else 0})
    total_qty = sum(r["qty"] for r in rows)
    if rows and total_qty:
        avg_margin_per_unit = sum(r["margin_paise"] for r in rows) / total_qty
        popular_cut = 0.7 * total_qty / len(rows)
        for r in rows:
            high = r["margin_per_unit_paise"] >= avg_margin_per_unit
            popular = r["qty"] >= popular_cut
            r["class"] = {(True, True): "star", (False, True): "plowhorse", (True, False): "puzzle",
                          (False, False): "dog"}[(high, popular)]
    rows.sort(key=lambda r: -r["margin_paise"])
    return {"days": days, "items": rows, "without_cost": no_cost}


def gst_summary(start: date, end: date, location_ids=None) -> dict:
    s, _ = _day_range(start)
    _, e = _day_range(end)
    lines = OrderLine.objects.filter(order__in=_paid(location_ids).filter(paid_at__gte=s, paid_at__lt=e))
    by_rate = [{"rate_pct": r["tax_bp"] / 100, "taxable_paise": r["taxable"], "tax_paise": r["tax"]}
               for r in lines.values("tax_bp").annotate(taxable=Sum("taxable_paise"), tax=Sum("tax_paise")).order_by("tax_bp")]
    by_hsn = [{"hsn": r["hsn_code"] or "—", "rate_pct": r["tax_bp"] / 100, "qty": float(r["qty"]),
               "taxable_paise": r["taxable"], "tax_paise": r["tax"]}
              for r in lines.values("hsn_code", "tax_bp").annotate(qty=Sum("qty"), taxable=Sum("taxable_paise"),
                                                                    tax=Sum("tax_paise")).order_by("hsn_code")]
    orders = _paid(location_ids).filter(paid_at__gte=s, paid_at__lt=e).aggregate(
        cgst=Sum("cgst_paise"), sgst=Sum("sgst_paise"), igst=Sum("igst_paise"), bills=Count("id"))
    return {"start": start.isoformat(), "end": end.isoformat(), "bills": orders["bills"] or 0,
            "cgst_paise": orders["cgst"] or 0, "sgst_paise": orders["sgst"] or 0, "igst_paise": orders["igst"] or 0,
            "by_rate": by_rate, "by_hsn": by_hsn}


def _cancelled_after_kitchen(day, location_ids=None) -> list[dict]:
    start, end = _day_range(day)
    orders = Order.objects.filter(updated_at__gte=start).exclude(cancellations=[])
    if location_ids is not None:
        orders = orders.filter(location_id__in=location_ids)
    out = []
    for o in orders:
        for c in o.cancellations:
            at = datetime.fromisoformat(c["at"]) if c.get("at") else None
            if at and start <= at < end:
                out.append({"bill": o.bill_number or "held", "item": c.get("name"), "qty": c.get("qty"),
                            "reason": c.get("reason"), "by": c.get("by_name", "")})
    return out


def money_check(day: date | None = None, location_ids=None) -> dict:
    """Discounts per person, voids, refunds and cash differences for a day."""
    day = day or timezone.localdate()
    start, end = _day_range(day)
    paid = _paid(location_ids).filter(paid_at__gte=start, paid_at__lt=end)
    discounts = defaultdict(lambda: {"bills": 0, "discount_paise": 0})
    for o in paid.filter(discount_paise__gt=0).select_related("created_by__user"):
        who = o.created_by.user.name if o.created_by_id and o.created_by.user else "Unknown"
        discounts[who]["bills"] += 1
        discounts[who]["discount_paise"] += o.discount_paise
    voids = Order.objects.filter(status=Order.Status.VOID, voided_at__gte=start, voided_at__lt=end)
    refunds = Refund.objects.filter(status=Refund.Status.APPROVED, approved_at__gte=start, approved_at__lt=end)
    shifts = CashShift.objects.filter(closed_at__gte=start, closed_at__lt=end)
    if location_ids is not None:
        voids, refunds = voids.filter(location_id__in=location_ids), refunds.filter(order__location_id__in=location_ids)
        shifts = shifts.filter(location_id__in=location_ids)
    return {
        "date": day.isoformat(),
        "discounts_by_person": [{"person": k, **v} for k, v in discounts.items()],
        "voids": [{"bill_number": o.bill_number, "total_paise": o.total_paise, "reason": o.void_reason}
                  for o in voids],
        "refunds": [{"credit_note": r.credit_note_number, "amount_paise": r.amount_paise, "reason": r.reason}
                    for r in refunds],
        "drawers": [{"location": s.location.name, "expected_paise": s.expected_paise, "counted_paise": s.counted_paise,
                     "counted": s.counted_paise is not None,
                     "difference_paise": (s.counted_paise - (s.expected_paise or 0)) if s.counted_paise is not None
                     else None} for s in shifts],
        "cancelled_after_kitchen": _cancelled_after_kitchen(day, location_ids)
    }


def customers_overview(today: date | None = None) -> dict:
    from customers import services as cs
    from customers.models import Customer, KhataEntry

    today = today or timezone.localdate()
    counts = defaultdict(int)
    birthdays = 0
    for c in Customer.objects.all():
        counts[cs.segment(c, today)] += 1
        birthdays += "birthday_week" in cs.flags(c, today)
    due = cs.due_back()
    owed = (KhataEntry.objects.values("customer_id", "customer__name").annotate(owed=Sum("amount_paise"))
            .filter(owed__gt=0).order_by("-owed"))
    return {
        "segments": dict(counts),
        "birthdays_this_week": birthdays,
        "due_back": due.count(),
        "due_back_opted_in": due.filter(marketing_opt_in=True).count(),
        "udhaar_outstanding_paise": sum(r["owed"] for r in owed),
        "top_udhaar": [{"name": r["customer__name"] or "Unnamed", "owed_paise": r["owed"]} for r in owed[:5]],
    }


def floor_and_checklists(day: date | None = None, location_ids=None) -> dict:
    from resources.models import ResourceEvent
    from tasks.models import Task

    day = day or timezone.localdate()
    tasks = Task.objects.filter(run_date=day)
    if location_ids is not None:
        tasks = tasks.filter(location_id__in=location_ids)
    now = timezone.now()
    lists = tasks.exclude(kind=Task.Kind.CLEANUP)
    cleanups = tasks.filter(kind=Task.Kind.CLEANUP)
    done_cleanups = cleanups.filter(status=Task.Status.DONE, done_at__isnull=False)
    minutes = [(t.done_at - t.created_at).total_seconds() / 60 for t in done_cleanups]
    start, end = _day_range(day)
    return {
        "date": day.isoformat(),
        "checklists_done": lists.filter(status=Task.Status.DONE).count(),
        "checklists_open": lists.filter(status=Task.Status.OPEN).count(),
        "checklists_overdue": lists.filter(status=Task.Status.OPEN, due_at__lt=now).count(),
        "cleanups_done": done_cleanups.count(),
        "cleanups_waiting": cleanups.filter(status=Task.Status.OPEN).count(),
        "average_cleaning_minutes": round(sum(minutes) / len(minutes), 1) if minutes else None,
        "cleaning_skipped_by_manager": ResourceEvent.objects.filter(override=True, created_at__gte=start,
                                                                    created_at__lt=end).count(),
    }


# ---- over a date range: sales by day, busy hours, items that didn't sell, sales by team member -------------------------

def _between(start: date, end: date, location_ids=None):
    s, _ = _day_range(start)
    _, e = _day_range(end)
    return _paid(location_ids).filter(paid_at__gte=s, paid_at__lt=e)


def sales_by_day(start: date, end: date, location_ids=None) -> dict:
    tz = timezone.get_current_timezone()
    rows = {r["d"]: r for r in _between(start, end, location_ids).annotate(d=TruncDate("paid_at", tzinfo=tz))
            .values("d").annotate(bills=Count("id"), sales=Sum("total_paise"), refunded=Sum("refunded_paise"),
                                  net=Sum("taxable_paise"), discount=Sum("discount_paise"),
                                  people=Sum("covers"))}
    days, d = [], start
    weekday_totals: dict[int, list[int]] = defaultdict(list)
    while d <= end:
        r = rows.get(d) or {}
        sales = (r.get("sales") or 0) - (r.get("refunded") or 0)
        bills = r.get("bills") or 0
        days.append({"date": d.isoformat(), "weekday": d.weekday(), "bills": bills, "sales_paise": sales,
                     "net_sales_paise": r.get("net") or 0, "discount_paise": r.get("discount") or 0,
                     "guests": r.get("people") or 0,
                     "average_bill_paise": round(sales / bills) if bills else 0})
        weekday_totals[d.weekday()].append(sales)
        d += timedelta(days=1)
    total = sum(x["sales_paise"] for x in days)
    bills = sum(x["bills"] for x in days)
    open_days = [x for x in days if x["bills"]]
    best = max(open_days, key=lambda x: x["sales_paise"], default=None)
    return {
        "start": start.isoformat(), "end": end.isoformat(), "days": days,
        "sales_paise": total, "bills": bills, "average_bill_paise": round(total / bills) if bills else 0,
        **guests(_between(start, end, location_ids)),
        "average_day_paise": round(total / len(open_days)) if open_days else 0, "days_open": len(open_days),
        "best_day": {"date": best["date"], "sales_paise": best["sales_paise"]} if best else None,
        "by_weekday": [{"weekday": w, "average_sales_paise": round(sum(v) / len(v)) if v else 0}
                       for w, v in sorted(weekday_totals.items())],
    }


def busy_hours(days: int = 28, location_ids=None, today: date | None = None) -> dict:
    """Average sales and bills for each weekday and hour over recent weeks: when to staff up, when to run offers."""
    from django.db.models.functions import ExtractIsoWeekDay

    today = today or timezone.localdate()
    start = today - timedelta(days=days)
    tz = timezone.get_current_timezone()
    occurrences = defaultdict(int)  # how many Mondays, Tuesdays... are in the window
    d = start
    while d < today:
        occurrences[d.weekday()] += 1
        d += timedelta(days=1)
    cells = defaultdict(lambda: {"bills": 0, "sales": 0})
    for r in (_between(start, today - timedelta(days=1), location_ids)
              .annotate(w=ExtractIsoWeekDay("paid_at", tzinfo=tz), h=ExtractHour("paid_at", tzinfo=tz))
              .values("w", "h").annotate(bills=Count("id"), sales=Sum("total_paise"))):
        cells[(r["w"] - 1, r["h"])] = {"bills": r["bills"], "sales": r["sales"] or 0}
    grid = [{"weekday": w, "hour": h,
             "bills": round(cells[(w, h)]["bills"] / occurrences[w], 1) if occurrences[w] else 0,
             "sales_paise": round(cells[(w, h)]["sales"] / occurrences[w]) if occurrences[w] else 0}
            for w in range(7) for h in range(24)]
    busy = sorted((c for c in grid if c["bills"]), key=lambda c: -c["sales_paise"])
    return {"days": days, "cells": grid, "busiest": busy[:3],
            "quietest_open": sorted(busy, key=lambda c: c["sales_paise"])[:3]}


def unsold_items(days: int = 30, location_ids=None) -> dict:
    """Active items with no sale in the window, with when each last sold: candidates to drop, promote or fix."""
    from django.db.models import Max

    from catalog.models import Item

    since = timezone.now() - timedelta(days=days)
    sold = set(OrderLine.objects.filter(order__in=_paid(location_ids).filter(paid_at__gte=since))
               .exclude(item_id=None).values_list("item_id", flat=True).distinct())
    last = dict(OrderLine.objects.filter(order__in=_paid(location_ids)).exclude(item_id=None)
                .values("item_id").annotate(at=Max("order__paid_at")).values_list("item_id", "at"))
    rows = []
    for item in Item.objects.filter(is_active=True, is_combo=False).select_related("category").order_by("name"):
        if item.id in sold:
            continue
        rows.append({"item_id": str(item.id), "name": item.name, "category": item.category.name if item.category_id else "",
                     "price_paise": item.price_paise, "last_sold_at": last.get(item.id),
                     "added_recently": item.created_at >= since})
    return {"days": days, "items": rows, "active_items": Item.objects.filter(is_active=True, is_combo=False).count()}


def table_performance(start: date, end: date, location_ids=None) -> dict:
    """Each table's turnover between start and end: parties served (bills), guests, sales, average bill, time at the
    table (bill opened to paid) and parties a day, plus how all sales split between tables, takeaway and the counter."""
    from django.db.models import Avg, DurationField, ExpressionWrapper

    from resources.models import Resource

    orders = _between(start, end, location_ids)
    tz = timezone.get_current_timezone()
    days_open = orders.annotate(d=TruncDate("paid_at", tzinfo=tz)).values("d").distinct().count()
    sat = ExpressionWrapper(F("paid_at") - F("created_at"), output_field=DurationField())
    by_table = {r["resource_id"]: r for r in orders.filter(resource__isnull=False).values("resource_id").annotate(
        bills=Count("id"), people=Sum("covers"), sales=Sum("total_paise"), refunded=Sum("refunded_paise"),
        sat=Avg(sat, filter=Q(created_at__lt=F("paid_at"))))}
    tables = Resource.objects.filter(is_active=True).select_related("floor").order_by("floor__position", "position",
                                                                                         "name")
    if location_ids is not None:
        tables = tables.filter(location_id__in=location_ids)
    rows = []
    for t in tables:
        r = by_table.get(t.id) or {}
        bills, sales = r.get("bills") or 0, (r.get("sales") or 0) - (r.get("refunded") or 0)
        rows.append({"id": str(t.id), "name": t.name, "floor": t.floor.name if t.floor_id else "", "capacity": t.capacity,
                     "bills": bills, "guests": r.get("people") or 0, "sales_paise": sales,
                     "average_bill_paise": round(sales / bills) if bills else 0,
                     "average_minutes": round(r["sat"].total_seconds() / 60) if r.get("sat") else None,
                     "parties_per_day": round(bills / days_open, 1) if days_open else 0})
    mix = {m: {"bills": 0, "sales_paise": 0} for m in ("dine_in", "takeaway", "counter", "other")}
    for r in orders.values("mode").annotate(bills=Count("id"), sales=Sum("total_paise"), refunded=Sum("refunded_paise")):
        key = r["mode"] if r["mode"] in mix else "other"
        mix[key]["bills"] += r["bills"]
        mix[key]["sales_paise"] += (r["sales"] or 0) - (r["refunded"] or 0)
    return {"start": start.isoformat(), "end": end.isoformat(), "days_open": days_open, "tables": rows,
            "by_mode": mix, "table_sales_paise": sum(x["sales_paise"] for x in rows)}


def staff_performance(start: date, end: date, location_ids=None) -> dict:
    """Sales by team member: who did each line (a stylist, a server), else who billed it."""
    from django.db.models.functions import Coalesce

    from tenancy.models import Membership

    lines = (OrderLine.objects.filter(order__in=_between(start, end, location_ids))
             .annotate(person=Coalesce("staff_id", "order__created_by_id"))
             .values("person").annotate(sales=Sum("taxable_paise"), bills=Count("order_id", distinct=True),
                                        lines=Count("id"), units=Sum("qty"),
                                        services=Count("id", filter=Q(kind="service"))))
    names = {m.id: (m.user.name if m.user_id else "", m.role.name if m.role_id else "")
             for m in Membership.objects.select_related("user", "role")}
    discounts = {r["created_by_id"]: r["d"] for r in _between(start, end, location_ids).values("created_by_id")
                 .annotate(d=Sum("discount_paise"))}
    rows = []
    for r in lines:
        name, role = names.get(r["person"], ("Unknown", ""))
        rows.append({"membership_id": str(r["person"]) if r["person"] else None, "name": name or "Unknown",
                     "role": role, "sales_paise": int(r["sales"] or 0), "bills": r["bills"], "lines": r["lines"],
                     "units": float(r["units"] or 0), "services": r["services"],
                     "discount_given_paise": int(discounts.get(r["person"]) or 0),
                     "average_bill_paise": round((r["sales"] or 0) / r["bills"]) if r["bills"] else 0})
    rows.sort(key=lambda x: -x["sales_paise"])
    return {"start": start.isoformat(), "end": end.isoformat(), "people": rows,
            "sales_paise": sum(x["sales_paise"] for x in rows)}

