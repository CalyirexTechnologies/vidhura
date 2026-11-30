"""The end-of-day sales report by email: the day's real figures, sent to the owner's address at the time they pick.

Every figure comes from the records through the tested report functions (sales/reports.py for the day, and the CA
pack's receipts-by-mode and dues logic in money/ca.py), never from the AI. Observations and follow-ups are plain rules
over those same figures. A scheduled report is recorded once per day and time slot (home.ReportDelivery), so it can
never go twice; a failed send is tried again with a growing gap, and every try is in the delivery log.
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.utils import timezone
from django.utils.html import escape

from .models import EOD_METRICS, DigestSettings, ReportDelivery

log = logging.getLogger(__name__)

OVERDUE_DAYS = 30  # udhaar unpaid for longer than this is "overdue"
CATCH_UP = timedelta(hours=3)  # a report missed (computer asleep, scheduler late) still goes within 3 hours
RETRY_GAPS = [timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=45)]  # then it is marked failed
MAX_ATTEMPTS = len(RETRY_GAPS) + 1
HELD_NOTE = ("Email isn't set up yet (SMTP_USER and SMTP_PASSWORD are missing), so the report was kept as a preview "
             "and nothing was sent.")


def _r(paise) -> str:
    return f"₹{(paise or 0) / 100:,.0f}"


def _pct(now: int, before: int) -> int | None:
    return round((now - before) * 100 / before) if before else None


def settings_row() -> DigestSettings:
    return DigestSettings.objects.first() or DigestSettings.objects.create()


def zone(s: DigestSettings | None = None) -> ZoneInfo:
    """The report's time zone: the one picked for the report, else the business's, else India."""
    from core.context import current_tenant_id
    from tenancy.models import Tenant

    name = (s.timezone if s else "") or (Tenant.objects.filter(id=current_tenant_id()).values_list("timezone", flat=True)
                                        .first() or settings.TIME_ZONE)
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(settings.TIME_ZONE)


# ---- the figures --------------------------------------------------------------------------------------------------------

def build(day: date | None = None) -> dict:
    """Every section of the report for one local day. Pure reads; safe to call as often as you like."""
    from customers.models import Customer
    from money import ca
    from sales import reports
    from sales.models import Order, OrderLine

    day = day or timezone.localdate()
    s = reports.day_summary(day)
    prev = reports.day_summary(day - timedelta(days=1))
    start, end = reports._day_range(day)  # the same day boundaries as every other report
    orders = reports._paid().filter(paid_at__gte=start, paid_at__lt=end)
    money = reports.money_check(day)
    gst = reports.gst_summary(day, day)
    pack = ca.build(day, day)

    # Payments received: the CA pack's receipts by mode (money on bills + udhaar collected - refunds paid out).
    receipts = [r for r in pack["receipts"]["rows"] if not r["mode"].startswith("Udhaar")]
    on_credit = next((r for r in pack["receipts"]["rows"] if r["mode"].startswith("Udhaar")), None)
    methods = [{"method": r["mode"], "payments": r["payments"], "on_bills_paise": r["on_bills_paise"],
                "udhaar_collected_paise": r["udhaar_collected_paise"], "refunds_paid_paise": r["refunds_paid_paise"],
                "net_paise": r["net_paise"]} for r in receipts if r["payments"] or r["net_paise"]
               or r["udhaar_collected_paise"] or r["refunds_paid_paise"]]

    # Pending: bills still open (held, not paid) and udhaar owed, as at the end of the day; overdue = older than 30 days.
    owed = pack["receivables"]
    overdue = [r for r in owed if r["days_outstanding"] > OVERDUE_DAYS]
    open_bills = Order.objects.filter(status=Order.Status.OPEN, created_at__lt=end).aggregate(n=Count("id"),
                                                                                            s=Sum("total_paise"))

    items = [{"name": r["name"], "qty": float(r["qty"] or 0), "sales_paise": r["sales"] or 0}
             for r in OrderLine.objects.filter(order__in=orders).values("name")
             .annotate(qty=Sum("qty"), sales=Sum("total_paise")).order_by("-sales", "name")]
    new_people = list(Customer.objects.filter(created_at__gte=start, created_at__lt=end).order_by("created_at")
                      .values_list("name", flat=True))

    report = {
        "date": day.isoformat(),
        "sales": {"sales_paise": s["sales_paise"], "bills": s["bills"], "average_bill_paise": s["average_bill_paise"],
                  "net_sales_paise": s["net_sales_paise"], "guests": s["guests"]},
        "payments": {"received_paise": sum(r["net_paise"] for r in methods), "methods": methods,
                     "on_credit_paise": on_credit["on_bills_paise"] if on_credit else 0,
                     "reconciles": pack["receipts"]["reconciles"],
                     "difference_paise": pack["receipts"]["on_bills_total_paise"] - pack["receipts"]["sales_total_paise"]},
        "dues": {"owed_paise": pack["receivables_paise"], "customers": len(owed),
                 "overdue_paise": sum(r["balance_paise"] for r in overdue), "overdue_customers": len(overdue),
                 "overdue_after_days": OVERDUE_DAYS,
                 "top": [{"customer": r["customer"], "balance_paise": r["balance_paise"],
                          "days_outstanding": r["days_outstanding"]} for r in owed[:5]],
                 "open_bills": open_bills["n"] or 0, "open_bills_paise": open_bills["s"] or 0},
        "items": {"rows": items[:15], "others": len(items[15:]),
                  "others_paise": sum(r["sales_paise"] for r in items[15:])},
        "customers": {"new": len(new_people), "names": [n for n in new_people if n][:5]},
        "adjustments": {"refunds": len(money["refunds"]),
                        "refunds_paise": sum(r["amount_paise"] for r in money["refunds"]),
                        "voided_bills": len(money["voids"]),
                        "voided_paise": sum(v["total_paise"] for v in money["voids"]),
                        "discount_paise": s["discount_paise"], "gst_paise": s["gst_paise"],
                        "cgst_paise": gst["cgst_paise"], "sgst_paise": gst["sgst_paise"], "igst_paise": gst["igst_paise"]},
        "comparison": {"previous_date": prev["date"], "previous_sales_paise": prev["sales_paise"],
                       "previous_bills": prev["bills"], "change_pct": _pct(s["sales_paise"], prev["sales_paise"]),
                       "bills_change": s["bills"] - prev["bills"],
                       "last_week_sales_paise": s["same_day_last_week"]["sales_paise"],
                       "last_week_change_pct": _pct(s["sales_paise"], s["same_day_last_week"]["sales_paise"])},
    }
    report["observations"] = observations(report, money)
    report["headline"] = (f"{_r(s['sales_paise'])} from {s['bills']} bill{'s' if s['bills'] != 1 else ''}"
                          if s["bills"] else "No bills")
    return report


def observations(r: dict, money: dict) -> dict:
    """Plain facts worth a look, and what to do about them: rules over the figures above, no AI."""
    seen, todo = [], []
    sales, comp, dues, adj = r["sales"], r["comparison"], r["dues"], r["adjustments"]
    if not sales["bills"]:
        seen.append("No bills were paid on this day.")
    if comp["change_pct"] is not None and abs(comp["change_pct"]) >= 10:
        word = "up" if comp["change_pct"] > 0 else "down"
        seen.append(f"Sales were {word} {abs(comp['change_pct'])}% on the day before ({_r(comp['previous_sales_paise'])}).")
    if comp["last_week_change_pct"] is not None and abs(comp["last_week_change_pct"]) >= 15:
        word = "above" if comp["last_week_change_pct"] > 0 else "below"
        seen.append(f"{abs(comp['last_week_change_pct'])}% {word} the same day last week "
                    f"({_r(comp['last_week_sales_paise'])}).")
    if r["items"]["rows"]:
        top = r["items"]["rows"][0]
        seen.append(f"Top seller: {top['name']} ({_r(top['sales_paise'])}, {top['qty']:g} sold).")
    if dues["overdue_customers"]:
        seen.append(f"{dues['overdue_customers']} customer{'s' if dues['overdue_customers'] > 1 else ''} owe "
                    f"{_r(dues['overdue_paise'])} for more than {OVERDUE_DAYS} days.")
        names = ", ".join(f"{t['customer']} ({_r(t['balance_paise'])})" for t in dues["top"]
                          if t["days_outstanding"] > OVERDUE_DAYS)[:200]
        todo.append(f"Follow up the overdue udhaar: {names}." if names else "Follow up the overdue udhaar.")
    if dues["open_bills"]:
        todo.append(f"{dues['open_bills']} bill{'s are' if dues['open_bills'] > 1 else ' is'} still open "
                    f"({_r(dues['open_bills_paise'])}): settle or cancel {'them' if dues['open_bills'] > 1 else 'it'}.")
    if adj["voided_bills"] or adj["refunds"]:
        seen.append(f"{adj['voided_bills']} bill{'s' if adj['voided_bills'] != 1 else ''} cancelled and "
                    f"{adj['refunds']} refund{'s' if adj['refunds'] != 1 else ''} ({_r(adj['refunds_paise'])}).")
        todo.append("Check the reasons for cancelled bills and refunds in Reports → Money check.")
    gross = sales["sales_paise"] + adj["discount_paise"]
    if gross and adj["discount_paise"] * 100 / gross >= 10:
        seen.append(f"Discounts were {round(adj['discount_paise'] * 100 / gross)}% of sales ({_r(adj['discount_paise'])}).")
        todo.append("Look at who gave discounts in Reports → Money check.")
    short = sum(-d["difference_paise"] for d in money["drawers"]
                if d["difference_paise"] is not None and d["difference_paise"] < 0)
    if short:
        seen.append(f"Cash drawer short by {_r(short)}.")
        todo.append("Recount the cash drawer and note the reason.")
    uncounted = [d["location"] for d in money["drawers"] if not d["counted"]]
    if uncounted:
        todo.append("Count the cash drawer at " + ", ".join(uncounted) + ".")
    from money.services import budgets_overview, over_line

    for b in budgets_overview():  # a spending group past its monthly budget (marketing counts campaigns sent)
        if b["over"]:
            seen.append(over_line(b))
            todo.append(f"Look at {b['label'].lower()} spending in Money, or raise its budget.")
    if not r["payments"]["reconciles"] and r["payments"]["difference_paise"]:
        todo.append(f"Payments recorded differ from bill totals by {_r(abs(r['payments']['difference_paise']))}: "
                    "check split payments.")
    return {"seen": seen, "follow_ups": todo}


# ---- the email ------------------------------------------------------------------------------------------------------------

def _rows_html(rows: list[tuple[str, str]]) -> str:
    cells = "".join(f'<tr><td style="padding:6px 0;color:#5f574e;font-size:14px">{escape(k)}</td>'
                    f'<td style="padding:6px 0;text-align:right;font-weight:700;font-size:14px">{escape(v)}</td></tr>'
                    for k, v in rows)
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{cells}</table>'


def _section(title: str, inner: str) -> str:
    return (f'<h2 style="margin:22px 0 6px;font-size:15px;color:#c2381b">{escape(title)}</h2>'
            f'<div style="border-top:1px solid #ece6de;padding-top:4px">{inner}</div>')


def sections(r: dict, metrics: list[str]) -> list[tuple[str, list[tuple[str, str]], list[str]]]:
    """(title, rows of label/value, extra lines) for each section the owner picked, in a fixed order."""
    out = []
    want = [m for m in EOD_METRICS if m in (metrics or list(EOD_METRICS))]
    for m in want:
        if m == "sales":
            s = r["sales"]
            rows = [("Total sales (after refunds)", _r(s["sales_paise"])), ("Bills (invoices)", str(s["bills"])),
                    ("Average bill", _r(s["average_bill_paise"])), ("Net of GST", _r(s["net_sales_paise"]))]
            if s["guests"]:
                rows.append(("Guests", str(s["guests"])))
            out.append(("Sales", rows, []))
        elif m == "payments":
            p = r["payments"]
            rows = [(x["method"], _r(x["net_paise"])) for x in p["methods"]]
            rows.append(("Total received", _r(p["received_paise"])))
            extra = []
            if p["on_credit_paise"]:
                extra.append(f"{_r(p['on_credit_paise'])} was billed on udhaar (credit), not received.")
            if any(x["udhaar_collected_paise"] for x in p["methods"]):
                extra.append("Includes udhaar collected; refunds paid out are taken off.")
            out.append(("Payments received", rows, extra))
        elif m == "dues":
            d = r["dues"]
            rows = [("Customers owe (udhaar)", f"{_r(d['owed_paise'])} · {d['customers']}"),
                    (f"Overdue (over {d['overdue_after_days']} days)", f"{_r(d['overdue_paise'])} · {d['overdue_customers']}"),
                    ("Bills still open (not paid)", f"{_r(d['open_bills_paise'])} · {d['open_bills']}")]
            extra = [f"{t['customer']}: {_r(t['balance_paise'])}, {t['days_outstanding']} days" for t in d["top"]]
            out.append(("Pending and overdue payments", rows, extra))
        elif m == "items":
            i = r["items"]
            rows = [(f"{x['name']} × {x['qty']:g}", _r(x["sales_paise"])) for x in i["rows"]]
            if i["others"]:
                rows.append((f"{i['others']} more", _r(i["others_paise"])))
            out.append(("Sales by service or product", rows or [("Nothing sold", "-")], []))
        elif m == "customers":
            c = r["customers"]
            out.append(("New customers", [("Added today", str(c["new"]))], [", ".join(c["names"])] if c["names"] else []))
        elif m == "adjustments":
            a = r["adjustments"]
            rows = [("Refunds", f"{_r(a['refunds_paise'])} · {a['refunds']}"),
                    ("Cancelled bills", f"{_r(a['voided_paise'])} · {a['voided_bills']}"),
                    ("Discounts", _r(a["discount_paise"])), ("GST collected", _r(a["gst_paise"]))]
            if a["igst_paise"]:
                rows.append(("of which IGST", _r(a["igst_paise"])))
            elif a["gst_paise"]:
                rows.append(("CGST + SGST", f"{_r(a['cgst_paise'])} + {_r(a['sgst_paise'])}"))
            out.append(("Refunds, discounts and taxes", rows, []))
        elif m == "comparison":
            c = r["comparison"]
            ch = c["change_pct"]
            rows = [(f"Day before ({c['previous_date']})", _r(c["previous_sales_paise"])),
                    ("Change", f"{'+' if ch and ch > 0 else ''}{ch}%" if ch is not None else "-"),
                    ("Bills, day before", str(c["previous_bills"])),
                    ("Same day last week", _r(c["last_week_sales_paise"]))]
            out.append(("Compared with the day before", rows, []))
        elif m == "observations":
            o = r["observations"]
            lines = o["seen"] + [f"To do: {x}" for x in o["follow_ups"]]
            out.append(("Observations and follow-ups", [], lines or ["Nothing unusual."]))
    return out


def render(r: dict, business: str, metrics: list[str]) -> tuple[str, str, str, str]:
    """(subject, plain text, HTML, CSV) for one report."""
    from messaging import email

    day = date.fromisoformat(r["date"])
    subject = f"{business}: {day:%a %d %b} sales report · {r['headline']}"
    parts = sections(r, metrics)
    text = [f"{business}: sales report for {day:%A %d %B %Y}", r["headline"], ""]
    html = [f'<p style="margin:0 0 4px;font-size:26px;font-weight:800">{escape(_r(r["sales"]["sales_paise"]))}</p>'
            f'<p style="margin:0;color:#5f574e">{escape(r["headline"])} on {day:%A %d %B}</p>']
    for title, rows, extra in parts:
        text.append(title.upper())
        text += [f"  {k}: {v}" for k, v in rows] + [f"  {x}" for x in extra] + [""]
        inner = (_rows_html(rows) if rows else "") + "".join(
            f'<p style="margin:6px 0;font-size:14px;line-height:1.5">{escape(x)}</p>' for x in extra)
        html.append(_section(title, inner))
    text.append("Every figure is from your Vidhura records for this day.")
    footer = "Every figure is from your Vidhura records for this day. Change what's included in Settings → Daily report. "
    body = email.layout(business, f"Sales report · {day:%d %b %Y}", "".join(html), escape(footer))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["section", "item", "value"])
    for title, rows, extra in parts:
        for k, v in rows:
            w.writerow([title, k, v])
        for x in extra:
            w.writerow([title, "", x])
    return subject, "\n".join(text), body, buf.getvalue()


# ---- sending, scheduling and retrying -----------------------------------------------------------------------------------

def _business() -> str:
    from core.context import current_tenant_id
    from tenancy.models import Tenant

    return Tenant.objects.get(id=current_tenant_id()).name


def deliver(d: ReportDelivery, metrics: list[str] | None = None) -> ReportDelivery:
    """Build and email one report; record what happened. A failure is retried later (scheduled ones by the scheduler,
    up to 4 tries in all) and never raises."""
    from audit.services import record
    from messaging import email

    s = settings_row()
    metrics = metrics if metrics is not None else s.email_metrics
    d.attempts += 1
    d.status, d.error = ReportDelivery.Status.SENDING, ""
    try:
        with timezone.override(zone(s)):
            r = build(d.report_date)
        business = _business()
        subject, text, html, sheet = render(r, business, metrics)
        d.summary = r["headline"][:200]
        channel = email.send(d.to, subject, text, html, feature="email.transactional", module="home",
                             from_name=business,
                             attachments=[(f"sales-{d.report_date.isoformat()}.csv", sheet.encode("utf-8"), "text/csv")])
    except Exception as exc:  # noqa: BLE001 - SMTP and report errors both mean "try again later"
        d.error = (str(exc) or type(exc).__name__)[:300]
        if d.attempts < MAX_ATTEMPTS:
            d.status, d.next_attempt_at = ReportDelivery.Status.RETRY, timezone.now() + RETRY_GAPS[d.attempts - 1]
        else:
            d.status, d.next_attempt_at = ReportDelivery.Status.FAILED, None
        log.warning("Daily report email to %s failed (try %s): %s", d.to, d.attempts, exc)
    else:
        d.next_attempt_at = None
        if channel == "email":
            d.status, d.sent_at = ReportDelivery.Status.SENT, timezone.now()
        else:
            d.status, d.error = ReportDelivery.Status.HELD, HELD_NOTE
    d.save()
    record(f"home.report_email_{d.status}", entity=d,
           summary=f"Daily report for {d.report_date:%d %b} to {d.to}: {d.status}" + (f" ({d.error})" if d.error else ""))
    return d


def send_now(to: str, day: date | None = None, membership=None) -> ReportDelivery:
    """Email the report now (the button, or "email it to the owner" by voice)."""
    s = settings_row()
    day = day or timezone.localtime(timezone.now(), zone(s)).date()
    d = ReportDelivery.objects.create(channel="email", trigger=ReportDelivery.Trigger.MANUAL, report_date=day,
                                      to=to, requested_by=membership)
    return deliver(d)


def slot_due(slot: str, local: datetime, window: timedelta) -> date | None:
    """The report day a HH:MM slot is due for at this local time, or None. A slot before 4 am reports the day before."""
    try:
        hh, mm = (int(x) for x in slot.split(":"))
    except ValueError:
        return None
    at = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if not timedelta(0) <= local - at < window:
        return None
    return local.date() - timedelta(days=1) if hh < 4 else local.date()


def claim(channel: str, report_date: date, slot: str, to: str) -> ReportDelivery | None:
    """Take this day's slot, or None if it was already taken (by an earlier run, or another scheduler right now)."""
    try:
        with transaction.atomic():
            d, made = ReportDelivery.objects.get_or_create(
                channel=channel, trigger=ReportDelivery.Trigger.SCHEDULE, report_date=report_date, slot=slot,
                defaults={"to": to})
    except IntegrityError:
        return None
    return d if made else None


def run_email(now: datetime) -> list[str]:
    """The scheduler's part: retries that are due, then today's email report if its time has come."""
    s = settings_row()
    done = []
    for d in ReportDelivery.objects.filter(channel="email", status=ReportDelivery.Status.RETRY,
                                           next_attempt_at__lte=now):
        deliver(d)
        done.append(f"report email retry {d.attempts}: {d.status}")
    if s.email and s.email_active and s.email_time:
        local = timezone.localtime(now, zone(s))
        day = slot_due(s.email_time, local, CATCH_UP)
        if day is not None and (d := claim("email", day, s.email_time, s.email)) is not None:
            deliver(d)
            done.append(f"report email for {day:%d %b}: {d.status}")
    return done


def allowed_recipients() -> set[str]:
    """Where a report may be emailed: the address set for it, and the email of an owner or manager."""
    from tenancy.models import Membership

    s = settings_row()
    out = {s.email.lower()} if s.email else set()
    for m in Membership.objects.filter(status="active").select_related("user", "role"):
        if m.user and m.user.email and m.role.key in ("owner", "admin", "location_manager"):
            out.add(m.user.email.lower())
    return out
