"""The hourly store pulse: a short email to the owner on the hour, during business hours, with how the day is going.

Sales so far today, bills and the average bill, each against the same clock time yesterday; the last hour; the top
three items; payments by method; bills still open; what needs the owner now (cash short, stock running low, tables
waiting); and one note worth knowing. Every figure is read from the records with the same rules as sales/reports.py
(a sale counts when it is paid, voided bills drop out, refunds are taken off) and the home feed's own checks; nothing
is guessed or written by the AI.

Each pulse is claimed once per day and hour (home.ReportDelivery with channel "pulse" and slot "HH:00", the same
unique slot the end-of-day report uses), so running the scheduler every few minutes, or twice at once, never sends
the same hour twice. Off unless the owner turns it on (DigestSettings.pulse_active).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db.models import Count, Min, Sum
from django.utils import timezone
from django.utils.html import escape

from .eod import HELD_NOTE, _pct, _r, claim, settings_row, zone
from .models import DigestSettings, ReportDelivery

log = logging.getLogger(__name__)

CHANNEL = "pulse"  # ReportDelivery.channel for the hourly email
WINDOW = timedelta(minutes=20)  # a pulse the scheduler reaches late still goes within 20 minutes of the hour
RETRY_AFTER = timedelta(minutes=5)
MAX_ATTEMPTS = 3
STALE = timedelta(minutes=55)  # a pulse still failing this long after its hour is dropped: the next one replaces it
METHODS = {"upi": "UPI", "cash": "Cash", "card": "Card", "udhaar": "Udhaar (credit)", "other": "Other"}
# What the pulse calls urgent, from the home feed: money, stock and tables first, then anything else marked high.
URGENT_KINDS = {"cash_short", "stock_out", "stock_low", "cleaning_overdue", "not_in", "over_budget"}
FEED_PERMS = {"sales.drawer.manage", "reports.sales.view", "inventory.stock.view", "resources.status.view",
              "people.attendance.view", "sales.orders.view", "customers.records.view"}

# The email's colours: warm neutrals, the brand orange only for what needs attention.
INK, MUTED, FAINT, RULE, PAGE, CARD, WASH, ALERT_BG, ACCENT = (
    "#231f1b", "#6f665d", "#9a8f83", "#ece5dd", "#f4f0ea", "#ffffff", "#f8f4ef", "#fdf0ea", "#e32e12")
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,'Noto Sans',sans-serif"


# ---- time words -----------------------------------------------------------------------------------------------------------

def _hour(h: int) -> str:
    """9 -> '9 am', 12 -> '12 pm', 0 -> '12 am'."""
    return f"{(h % 12) or 12} {'am' if h % 24 < 12 else 'pm'}"


def _clock(dt: datetime) -> str:
    return f"{(dt.hour % 12) or 12}:{dt.minute:02d} {'am' if dt.hour < 12 else 'pm'}"


def _ago(minutes: int) -> str:
    h, m = divmod(max(minutes, 0), 60)
    return f"{h} h {m} min" if h else f"{m} min"


# ---- the figures ------------------------------------------------------------------------------------------------------------

def _totals(orders) -> dict:
    """Bills, sales after refunds and the average bill: the same sums as reports.day_summary."""
    agg = orders.aggregate(bills=Count("id"), sales=Sum("total_paise"), refunded=Sum("refunded_paise"))
    bills = agg["bills"] or 0
    sales = (agg["sales"] or 0) - (agg["refunded"] or 0)
    return {"bills": bills, "sales_paise": sales, "average_bill_paise": round(sales / bills) if bills else 0,
            "refunded_paise": agg["refunded"] or 0}


def build(now: datetime | None = None) -> dict:
    """The pulse's figures as at `now` (local time from the active time zone). Pure reads."""
    from sales import reports
    from sales.models import Order, OrderLine, Payment

    now = now or timezone.now()
    local = timezone.localtime(now)
    today = local.date()
    tz = timezone.get_current_timezone()
    start, _ = reports._day_range(today)  # the same day boundaries as every other report
    y_start, _ = reports._day_range(today - timedelta(days=1))
    y_cut = timezone.make_aware(datetime.combine(today - timedelta(days=1), local.time().replace(tzinfo=None)), tz)

    orders = reports._paid().filter(paid_at__gte=start, paid_at__lte=now)
    sales = _totals(orders)
    before = _totals(reports._paid().filter(paid_at__gte=y_start, paid_at__lte=y_cut))
    last_hour = _totals(orders.filter(paid_at__gt=now - timedelta(hours=1)))

    top = [{"name": r["name"], "qty": float(r["qty"] or 0), "sales_paise": r["sales"] or 0}
           for r in OrderLine.objects.filter(order__in=orders).values("name")
           .annotate(qty=Sum("qty"), sales=Sum("total_paise")).order_by("-sales", "name")[:3]]

    pays = list(Payment.objects.filter(order__in=orders).values("method")
                .annotate(n=Count("id"), s=Sum("amount_paise")).order_by("-s", "method"))
    paid_total = sum(p["s"] or 0 for p in pays)
    payments = [{"method": p["method"], "label": METHODS.get(p["method"], p["method"].title()), "payments": p["n"],
                 "amount_paise": p["s"] or 0,
                 "share_pct": round((p["s"] or 0) * 100 / paid_total) if paid_total else 0} for p in pays if p["s"]]

    held = Order.objects.filter(status=Order.Status.OPEN, created_at__lte=now)
    agg = held.aggregate(n=Count("id"), s=Sum("total_paise"), oldest=Min("created_at"))
    oldest = [{"label": o.resource.name if o.resource_id else (o.bill_number or "Held bill"),
               "total_paise": o.total_paise, "minutes": int((now - o.created_at).total_seconds() // 60)}
              for o in held.select_related("resource").order_by("created_at")[:3]]

    r = {
        "at": local.isoformat(), "date": today.isoformat(), "time": _clock(local),
        "sales": sales,
        "yesterday": {**before, "date": (today - timedelta(days=1)).isoformat(), "until": _clock(local)},
        "change": {"sales_pct": _pct(sales["sales_paise"], before["sales_paise"]),
                   "bills": sales["bills"] - before["bills"],
                   "average_pct": _pct(sales["average_bill_paise"], before["average_bill_paise"])},
        "last_hour": last_hour,
        "top_items": top,
        "payments": {"methods": payments, "total_paise": paid_total},
        "open_bills": {"count": agg["n"] or 0, "total_paise": agg["s"] or 0,
                       "oldest_minutes": int((now - agg["oldest"]).total_seconds() // 60) if agg["oldest"] else None,
                       "oldest": oldest},
        "urgent": urgent(),
    }
    r["note"] = note(r, local)
    r["headline"] = (f"{_r(sales['sales_paise'])} from {sales['bills']} bill{'s' if sales['bills'] != 1 else ''}"
                     if sales["bills"] else "No bills yet")
    return r


def urgent(limit: int = 4) -> list[dict]:
    """What needs the owner now, from the home feed's checks: cash short, stock out or low, tables waiting too long
    to be cleaned, people not in, then anything else marked high."""
    from .services import SEVERITY_RANK, feed

    seen, out = set(), []
    for i in sorted(feed(FEED_PERMS), key=lambda i: SEVERITY_RANK.get(i["severity"], 3)):
        if (i["kind"] in URGENT_KINDS or i["severity"] == "high") and i["title"] not in seen:
            seen.add(i["title"])
            out.append({"kind": i["kind"], "severity": i["severity"], "title": i["title"], "detail": i["detail"]})
    return out[:limit]


def note(r: dict, local: datetime) -> str:
    """One thing worth knowing, by plain rules over the records: the busiest hour still to come today (from the
    last four weeks of this weekday), else the best seller so far."""
    from sales import reports

    if local.hour < 23:
        cells = reports.busy_hours(28, today=local.date())["cells"]
        ahead = [c for c in cells if c["weekday"] == local.weekday() and c["hour"] > local.hour and c["bills"]]
        if ahead:
            best = max(ahead, key=lambda c: (c["sales_paise"], -c["hour"]))
            return (f"{_hour(best['hour'])} to {_hour(best['hour'] + 1)} is usually your busiest {local:%A} hour still "
                    f"to come: about {_r(best['sales_paise'])} from {best['bills']:g} bills, averaged over the last "
                    "4 weeks. Plan staff and stock for it.")
    if r["top_items"]:
        t = r["top_items"][0]
        return f"Best seller so far today: {t['name']} ({t['qty']:g} sold, {_r(t['sales_paise'])})."
    return "No bills paid yet today."


# ---- the email --------------------------------------------------------------------------------------------------------------

def _delta(pct: int | None, words: str) -> tuple[str, str]:
    """('▲ 8% on yesterday by 10:52 am', colour). Down is in the accent: it is what needs a look."""
    if pct is None:
        return "", MUTED
    if pct == 0:
        return f"Level with {words}", MUTED
    return (f"{'▲' if pct > 0 else '▼'} {abs(pct)}% on {words}", INK if pct > 0 else ACCENT)


def _label(text: str, pad: str = "26px 0 8px") -> str:
    return (f'<tr><td style="padding:{pad};font-family:{FONT};font-size:11px;line-height:16px;font-weight:700;'
            f'letter-spacing:0.08em;text-transform:uppercase;color:{FAINT}">{escape(text)}</td></tr>')


def _row(left: str, right: str, middle: str | None = None, last: bool = False) -> str:
    border = "" if last else f"border-bottom:1px solid {RULE};"
    mid = (f'<td align="right" width="1%" style="padding:10px 14px;{border}font-family:{FONT};font-size:13px;'
           f'color:{MUTED};white-space:nowrap">{middle}</td>') if middle is not None else ""
    return (f'<tr><td style="padding:10px 0;{border}font-family:{FONT};font-size:15px;line-height:21px;color:{INK}">'
            f'{left}</td>{mid}<td align="right" style="padding:10px 0;{border}font-family:{FONT};font-size:15px;'
            f'font-weight:700;color:{INK};white-space:nowrap;font-variant-numeric:tabular-nums">{right}</td></tr>')


def _table(rows: list[str]) -> str:
    return ('<tr><td><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
            + "".join(rows) + "</table></td></tr>")


def _stat(label: str, value: str, sub: str, pad: str) -> str:
    return (f'<td width="33%" valign="top" style="padding:{pad}">'
            f'<div style="font-family:{FONT};font-size:12px;line-height:16px;color:{MUTED}">{escape(label)}</div>'
            f'<div style="font-family:{FONT};font-size:22px;line-height:30px;font-weight:700;color:{INK};'
            f'font-variant-numeric:tabular-nums">{escape(value)}</div>'
            f'<div style="font-family:{FONT};font-size:12px;line-height:16px;color:{FAINT}">{escape(sub)}</div></td>')


def render(r: dict, business: str, s: DigestSettings | None = None) -> tuple[str, str, str]:
    """(subject, plain text, HTML) for one pulse. The HTML is tables with inline styles only, so it holds up in Gmail,
    Outlook and Apple Mail, light or dark."""
    s = s or settings_row()
    local = datetime.fromisoformat(r["at"])
    when = f"{r['time']}, {local:%a} {local.day} {local:%b}"
    sales, y, ch = r["sales"], r["yesterday"], r["change"]
    by = f"yesterday by {y['until']}"
    sales_delta, sales_colour = _delta(ch["sales_pct"], f"{by} ({_r(y['sales_paise'])})")
    if ch["sales_pct"] is None:
        sales_delta = f"Nothing paid {by}" if not y["bills"] else ""
    pct = ch["sales_pct"]
    text_delta = (f"nothing paid {by}" if pct is None and not y["bills"] else "" if pct is None
                  else f"level with {by} ({_r(y['sales_paise'])})" if pct == 0
                  else f"{'up' if pct > 0 else 'down'} {abs(pct)}% on {by} ({_r(y['sales_paise'])})")
    nxt = local.hour + 1
    next_line = (f"Next pulse at {_hour(nxt)}." if s.pulse_start <= nxt <= s.pulse_end
                 else f"Next pulse tomorrow at {_hour(s.pulse_start)}.")
    word = (f", up {ch['sales_pct']}% on yesterday" if ch["sales_pct"] and ch["sales_pct"] > 0
            else f", down {abs(ch['sales_pct'])}% on yesterday" if ch["sales_pct"] and ch["sales_pct"] < 0 else "")
    subject = f"{business} at {r['time']}: {r['headline']}{word}"
    preheader = f"{r['headline']}{word}. " + (f"{len(r['urgent'])} thing{'s' if len(r['urgent']) != 1 else ''} "
                                              "need you." if r["urgent"] else "Nothing urgent.")
    ob = r["open_bills"]

    # ---- plain text
    text = [f"{business}: store pulse at {when}", "",
            f"Sales so far today: {_r(sales['sales_paise'])}" + (f", {text_delta}" if text_delta else ""),
            f"Bills: {sales['bills']} (yesterday by {y['until']}: {y['bills']})",
            f"Average bill: {_r(sales['average_bill_paise'])} (yesterday: {_r(y['average_bill_paise'])})",
            f"Last hour: {_r(r['last_hour']['sales_paise'])} from {r['last_hour']['bills']} bills", ""]
    if r["urgent"]:
        text += ["NEEDS YOU NOW"] + [f"  {u['title']}" + (f" ({u['detail']})" if u["detail"] else "")
                                     for u in r["urgent"]] + [""]
    text += ["TOP ITEMS"] + ([f"  {n}. {t['name']} x {t['qty']:g}: {_r(t['sales_paise'])}"
                              for n, t in enumerate(r["top_items"], 1)] or ["  Nothing sold yet."]) + [""]
    text += ["PAYMENTS"] + ([f"  {p['label']}: {_r(p['amount_paise'])} ({p['share_pct']}%)"
                             for p in r["payments"]["methods"]] or ["  No payments yet."])
    if sales["refunded_paise"]:
        text.append(f"  Refunded on these bills: -{_r(sales['refunded_paise'])}")
    text.append("")
    text += ["OPEN BILLS", f"  {ob['count']} held, {_r(ob['total_paise'])}" if ob["count"] else "  None."]
    text += [f"  {o['label']}: {_r(o['total_paise'])}, open {_ago(o['minutes'])}" for o in ob["oldest"]] + [""]
    text += ["WORTH KNOWING", f"  {r['note']}", "",
             f"Every figure is from your Vidhura records up to {r['time']}. {next_line} "
             "Change the hours or turn it off in Settings > Daily report."]

    # ---- HTML
    body = []
    body.append(f'<tr><td style="padding:28px 28px 0">'
                f'<div style="font-family:{FONT};font-size:13px;line-height:18px;color:{MUTED}">Sales so far today</div>'
                f'<div style="font-family:{FONT};font-size:40px;line-height:48px;font-weight:700;letter-spacing:-0.02em;'
                f'color:{INK};font-variant-numeric:tabular-nums">{escape(_r(sales["sales_paise"]))}</div>'
                + (f'<div style="font-family:{FONT};font-size:14px;line-height:20px;font-weight:600;color:{sales_colour}">'
                   f'{escape(sales_delta)}</div>' if sales_delta else "")
                + "</td></tr>")
    bills_sub = f"Yesterday {y['bills']}" + (f" ({'+' if ch['bills'] > 0 else ''}{ch['bills']})" if ch["bills"] else "")
    lh = r["last_hour"]
    body.append(f'<tr><td style="padding:20px 28px 0"><table role="presentation" width="100%" cellpadding="0" '
                f'cellspacing="0" border="0" style="border-top:1px solid {RULE}"><tr>'
                + _stat("Bills", str(sales["bills"]), bills_sub, "16px 8px 0 0")
                + _stat("Average bill", _r(sales["average_bill_paise"]), f"Yesterday {_r(y['average_bill_paise'])}",
                        "16px 8px 0")
                + _stat("Last hour", _r(lh["sales_paise"]), f"{lh['bills']} bill{'s' if lh['bills'] != 1 else ''}",
                        "16px 0 0 8px")
                + "</tr></table></td></tr>")

    inner = []
    if r["urgent"]:
        items = "".join(
            f'<div style="padding-top:{"0" if n == 0 else "10px"};font-family:{FONT};font-size:14px;line-height:20px;'
            f'font-weight:600;color:{INK}">{escape(u["title"])}</div>'
            + (f'<div style="font-family:{FONT};font-size:13px;line-height:18px;color:{MUTED}">{escape(u["detail"])}</div>'
               if u["detail"] else "")
            for n, u in enumerate(r["urgent"]))
        inner.append(f'<tr><td style="padding:24px 0 0"><table role="presentation" width="100%" cellpadding="0" '
                     f'cellspacing="0" border="0"><tr><td bgcolor="{ALERT_BG}" style="background:{ALERT_BG};'
                     f'border-radius:12px;padding:16px 18px">'
                     f'<div style="padding-bottom:10px;font-family:{FONT};font-size:12px;line-height:16px;font-weight:700;'
                     f'letter-spacing:0.08em;text-transform:uppercase;color:{ACCENT}">Needs you now</div>{items}'
                     "</td></tr></table></td></tr>")
    inner.append(_label("Top items"))
    tops = r["top_items"]
    inner.append(_table([_row(f'<span style="color:{FAINT};font-variant-numeric:tabular-nums">{n}</span>&nbsp;&nbsp;'
                              f'{escape(t["name"])}', escape(_r(t["sales_paise"])), escape(f"× {t['qty']:g}"),
                              last=n == len(tops)) for n, t in enumerate(tops, 1)]
                        or [_row(f'<span style="color:{MUTED}">Nothing sold yet</span>', "", last=True)]))
    inner.append(_label("Payments"))
    pm = r["payments"]["methods"]
    refunded = sales["refunded_paise"]
    pay_rows = [_row(escape(p["label"]), escape(_r(p["amount_paise"])), f"{p['share_pct']}%",
                     last=n == len(pm) and not refunded) for n, p in enumerate(pm, 1)]
    if refunded:
        pay_rows.append(_row(f'<span style="color:{MUTED}">Refunded on these bills</span>',
                             f'<span style="font-weight:600">−{escape(_r(refunded))}</span>', "", last=True))
    inner.append(_table(pay_rows or [_row(f'<span style="color:{MUTED}">No payments yet</span>', "", last=True)]))
    inner.append(_label("Open bills"))
    if ob["count"]:
        rows = [_row(f"{ob['count']} held bill{'s' if ob['count'] != 1 else ''}", escape(_r(ob["total_paise"])), "",
                     last=not ob["oldest"])]
        rows += [_row(f'<span style="color:{MUTED}">{escape(o["label"])}</span>',
                      f'<span style="font-weight:600">{escape(_r(o["total_paise"]))}</span>',
                      escape(f"open {_ago(o['minutes'])}"), last=n == len(ob["oldest"]))
                 for n, o in enumerate(ob["oldest"], 1)]
        inner.append(_table(rows))
    else:
        inner.append(_table([_row(f'<span style="color:{MUTED}">None open</span>', "", last=True)]))
    inner.append(f'<tr><td style="padding:24px 0 28px"><table role="presentation" width="100%" cellpadding="0" '
                 f'cellspacing="0" border="0"><tr><td bgcolor="{WASH}" style="background:{WASH};border-radius:12px;'
                 f'padding:16px 18px"><div style="padding-bottom:6px;font-family:{FONT};font-size:11px;line-height:16px;'
                 f'font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:{FAINT}">Worth knowing</div>'
                 f'<div style="font-family:{FONT};font-size:14px;line-height:21px;color:{INK}">{escape(r["note"])}</div>'
                 "</td></tr></table></td></tr>")
    body.append('<tr><td style="padding:0 28px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                f'border="0">{"".join(inner)}</table></td></tr>')

    footer = (f"Every figure is from your Vidhura records up to {r['time']}. {next_line} "
              "Change the hours or turn it off in Settings → Daily report.")
    from messaging import email as mail

    # The one shared email design (messaging.email.layout), with the pulse's own card inside.
    html = mail.layout(business, subject,
                       '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
                       f'{"".join(body)}</table>', escape(footer), outlet=f"Store pulse · {when}",
                       preheader=preheader, bare=True)
    return subject, "\n".join(text), html


# ---- sending and scheduling ---------------------------------------------------------------------------------------------

def deliver(d: ReportDelivery, now: datetime | None = None) -> ReportDelivery:
    """Build and email one pulse to d.to; record what happened. A failure is tried again 5 minutes later (up to 3 tries,
    and only within its hour) and never raises."""
    from audit.services import record
    from core.context import current_tenant_id
    from messaging import email
    from tenancy.models import Tenant

    s = settings_row()
    now = now or timezone.now()
    d.attempts += 1
    d.status, d.error = ReportDelivery.Status.SENDING, ""
    try:
        with timezone.override(zone(s)):
            r = build(now)
            business = Tenant.objects.get(id=current_tenant_id()).name
            subject, text, html = render(r, business, s)
        d.summary = f"{r['time']}: {r['headline']}"[:200]
        channel = email.send(d.to, subject, text, html, feature="email.transactional", module="home",
                             from_name=business)
    except Exception as exc:  # noqa: BLE001 - SMTP and figure errors both mean "try again shortly"
        d.error = (str(exc) or type(exc).__name__)[:300]
        if d.attempts < MAX_ATTEMPTS:
            d.status, d.next_attempt_at = ReportDelivery.Status.RETRY, now + RETRY_AFTER
        else:
            d.status, d.next_attempt_at = ReportDelivery.Status.FAILED, None
        log.warning("Hourly pulse email to %s failed (try %s): %s", d.to, d.attempts, exc)
    else:
        d.next_attempt_at = None
        if channel == "email":
            d.status, d.sent_at = ReportDelivery.Status.SENT, timezone.now()
        else:
            d.status, d.error = ReportDelivery.Status.HELD, HELD_NOTE
    d.save()
    if d.status == ReportDelivery.Status.FAILED:
        record("home.pulse_email_failed", entity=d, summary=f"Hourly pulse {d.slot} to {d.to} failed ({d.error})")
    return d


def due_slot(s: DigestSettings, local: datetime) -> str | None:
    """The hour slot ('HH:00') due at this local time, or None: on the hour (up to 20 minutes late), between the start
    and end hours, both included."""
    if not s.pulse_start <= local.hour <= s.pulse_end:
        return None
    if local - local.replace(minute=0, second=0, microsecond=0) >= WINDOW:
        return None
    return f"{local.hour:02d}:00"


def run(now: datetime) -> list[str]:
    """The scheduler's part: pulses to try again, then this hour's pulse if it is due and not yet claimed."""
    s = settings_row()
    done = []
    for d in ReportDelivery.objects.filter(channel=CHANNEL, status=ReportDelivery.Status.RETRY, next_attempt_at__lte=now):
        if now - d.created_at >= STALE:
            d.status, d.next_attempt_at = ReportDelivery.Status.FAILED, None
            d.error = (f"{d.error} Not tried again: the next hour's pulse replaces it.").strip()[:300]
            d.save(update_fields=["status", "next_attempt_at", "error", "updated_at"])
            continue
        deliver(d, now)
        done.append(f"hourly pulse {d.slot} retry {d.attempts}: {d.status}")
    if not (s.pulse_active and s.email):
        return done
    local = timezone.localtime(now, zone(s))
    slot = due_slot(s, local)
    if slot and (d := claim(CHANNEL, local.date(), slot, s.email)) is not None:
        deliver(d, now)
        done.append(f"hourly pulse {slot}: {d.status}")
    return done


def send_this_hour(now: datetime | None = None) -> ReportDelivery | None:
    """Send this hour's pulse now, outside the 20-minute window (a first try, or a demo), claiming the hour's slot so
    the scheduler doesn't send it again. None if this hour's pulse was already claimed or there is no address."""
    s = settings_row()
    now = now or timezone.now()
    if not s.email:
        return None
    local = timezone.localtime(now, zone(s))
    d = claim(CHANNEL, local.date(), f"{local.hour:02d}:00", s.email)
    return deliver(d, now) if d is not None else None
