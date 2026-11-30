"""The owner's end-of-day report (spec §15): the day's numbers in a short WhatsApp message, at the times they pick.

Numbers come from the reports, never from the AI. Sent through MSG91 when it is set up; in development the
message is logged, so the screen and the schedule can be tried without sending anything.
"""

import logging
from datetime import timedelta

from django.utils import timezone

from sales import reports

log = logging.getLogger(__name__)


def _r(paise) -> str:
    return f"₹{(paise or 0) / 100:,.0f}"


def build(day=None, location_ids=None) -> dict:
    """The day so far against the same day last week, money to watch, and tomorrow's first things."""
    from home.services import feed

    day = day or timezone.localdate()
    s = reports.day_summary(day, location_ids)
    lw = s["same_day_last_week"]
    change = round((s["sales_paise"] - lw["sales_paise"]) * 100 / lw["sales_paise"]) if lw["sales_paise"] else None
    money = reports.money_check(day, location_ids)
    short = sum(-d["difference_paise"] for d in money["drawers"]
                if d["difference_paise"] is not None and d["difference_paise"] < 0)
    uncounted = [d["location"] for d in money["drawers"] if not d["counted"]]
    top = ", ".join(i["name"] for i in s["top_items"][:3])
    alerts = [i["title"] for i in feed({"sales.drawer.manage", "reports.sales.view", "inventory.stock.view",
                                        "money.expenses.view", "people.attendance.view"}, location_ids)
              if i["severity"] == "high"][:3]
    lines = [
        f"{day:%a %d %b}: {_r(s['sales_paise'])} from {s['bills']} bills"
        + (f" ({'+' if change >= 0 else ''}{change}% vs last {day:%A})" if change is not None else ""),
        f"Average bill {_r(s['average_bill_paise'])}" + (f"; top: {top}" if top else ""),
    ]
    if s["guests"]:
        lines.insert(1, f"{s['guests']} people came" + (f", {_r(s['per_guest_paise'])} each" if s["per_guest_paise"] else ""))
    if s["discount_paise"]:
        lines.append(f"Discounts {_r(s['discount_paise'])}")
    if money["voids"] or money["refunds"]:
        lines.append(f"{len(money['voids'])} cancelled, {len(money['refunds'])} refunded")
    if short:
        lines.append(f"Cash short by {_r(short)}")
    if uncounted:
        lines.append("Drawer not counted at " + ", ".join(uncounted))
    if alerts:
        lines.append("Needs you: " + "; ".join(alerts))
    from audit.insights import unusual

    odd = unusual(today=day)
    if odd:
        lines.append("Worth a look: " + "; ".join(o["text"] for o in odd[:2]))
    return {"date": day.isoformat(), "text": "\n".join(lines), "sales_paise": s["sales_paise"], "bills": s["bills"],
            "guests": s["guests"],
            "change_pct": change, "alerts": alerts}


def whatsapp_params(day=None, location_ids=None) -> list[str]:
    """The 7 values of the approved daily-sales template: shop, date, sales, bills, outlets, payments, top items."""
    from core.context import current_tenant_id
    from tenancy.models import Location, Tenant

    day = day or timezone.localdate()
    s = reports.day_summary(day, location_ids)
    locs = Location.objects.filter(is_active=True).order_by("created_at")
    if location_ids is not None:
        locs = locs.filter(id__in=location_ids)
    outlets = []
    for loc in locs:
        o = reports.day_summary(day, [loc.id])
        if o["bills"]:
            outlets.append(f"{loc.name} {_r(o['sales_paise'])} ({o['bills']} bills)")
    pays = ", ".join(f"{k.upper() if k == 'upi' else k.title()} {_r(v)}" for k, v in s["by_method"].items() if v)
    items = ", ".join(f"{i['name']} x{i['qty']:g}" for i in s["top_items"][:5])
    clean = lambda v: " ".join(str(v).split())[:180] or "-"  # noqa: E731 - WhatsApp values: one line, no tabs
    return [clean(Tenant.objects.get(id=current_tenant_id()).name), clean(f"{day:%a %d %b}"),
            clean(_r(s["sales_paise"])), clean(s["bills"]), clean("; ".join(outlets[:4]) or "No outlet split"),
            clean(pays or "No payments"), clean(items or "No sales")]


def send(owner_phone: str, text: str) -> str:
    from django.conf import settings

    from messaging.service import DeliveryError, _send, whatsapp_ready, wpp_live
    from metering.services import record_cost

    if wpp_live():
        from messaging import wpp

        wpp.send_text(owner_phone, text, feature="whatsapp.utility", module="home")
        return "whatsapp"
    if not whatsapp_ready("MSG91_WA_DIGEST_TEMPLATE"):
        log.info("DEV DIGEST to %s:\n%s", owner_phone, text)
        record_cost(feature="whatsapp.utility", module="home", provider="dev-echo", sku="otp.message",
                    quantities={"messages": 1}, simulated=True)
        return "dev"
    template = settings.MESSAGING.get("MSG91_WA_DIGEST_TEMPLATE", "")
    if settings.MESSAGING.get("MSG91_WA_DIGEST_PARAMS", "1") == "7":  # the 7-value daily-sales template
        return _send(phone=owner_phone, feature="whatsapp.utility", whatsapp_template=template,
                     whatsapp_params=whatsapp_params(), sms_template="", sms_vars={}, channels=["whatsapp"])
    if not template:
        raise DeliveryError("No approved WhatsApp template for the daily report")
    return _send(phone=owner_phone, feature="whatsapp.utility", whatsapp_template=template,
                 whatsapp_params=[text.replace("\n", " · ")[:900]], sms_template="", sms_vars={}, channels=["whatsapp"])


def close_stale_drawers() -> int:
    """Drawers left open from an earlier day are closed at night, uncounted, so tomorrow starts clean."""
    from audit.services import record
    from sales.models import CashShift
    from sales.services import shift_figures

    start_today = timezone.make_aware(timezone.datetime.combine(timezone.localdate(), timezone.datetime.min.time()))
    n = 0
    for shift in CashShift.objects.filter(status="open", created_at__lt=start_today):
        figures = shift_figures(shift)
        shift.status, shift.closed_at = "closed", timezone.now()
        shift.expected_paise = figures["expected_paise"]
        shift.note = (shift.note + " " if getattr(shift, "note", "") else "") + "Closed automatically at night, not counted."
        shift.save()
        record("drawer.auto_closed", entity=shift, summary=f"Drawer at {shift.location.name} closed automatically")
        n += 1
    return n


def due_now(times: list[str], now=None, window_minutes: int = 10) -> bool:
    """Is one of the owner's report times within the last few minutes? (The scheduler runs every 10 minutes.)"""
    now = timezone.localtime(now) if now else timezone.localtime()
    for t in times:
        try:
            hh, mm = (int(x) for x in t.split(":"))
        except ValueError:
            continue
        at = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if timedelta(0) <= now - at < timedelta(minutes=window_minutes):
            return True
    return False


def run_for_business(now, warn=log.warning, whatsapp: bool = True) -> list[str]:
    """One business's timed jobs (inside its tenant): the night clean-up, the WhatsApp report at each of its times,
    the end-of-day email (home/eod.py) and the hourly store pulse (home/pulse.py). Each report slot is recorded once (home.ReportDelivery), so running this
    every few minutes, or from two schedulers at once, never sends a report twice."""
    from home import eod
    from home.models import DigestSettings, ReportDelivery
    from tenancy.models import Membership

    done = []
    if now.hour >= 3:
        closed = close_stale_drawers()
        if closed:
            done.append(f"closed {closed} drawer(s)")
    s = DigestSettings.objects.first() or DigestSettings.objects.create()
    local = timezone.localtime(now, eod.zone(s))
    recently = s.last_sent_at and (now - s.last_sent_at).total_seconds() < 15 * 60
    if whatsapp and s.is_active and not recently:
        for slot in s.times:
            day = eod.slot_due(slot, local, timedelta(minutes=10))
            if day is None or (d := eod.claim("whatsapp", day, slot, "owners")) is None:
                continue
            report = build()
            errors, channels = [], set()
            for m in Membership.objects.filter(role__key="owner", status="active").select_related("user"):
                if m.user and m.user.phone:
                    try:
                        channels.add(send(m.user.phone, report["text"]))
                    except Exception as exc:  # noqa: BLE001 - the bridge or MSG91 refusing: log it, don't retry
                        errors.append(str(exc)[:120])
                        warn(f"report not sent ({exc})")
            d.status = (ReportDelivery.Status.FAILED if errors else ReportDelivery.Status.HELD if channels <= {"dev"}
                        else ReportDelivery.Status.SENT)
            d.error, d.summary, d.attempts = "; ".join(errors)[:300], report["text"].split("\n")[0][:200], 1
            d.sent_at = None if errors else timezone.now()
            d.save()
            s.last_sent_at = timezone.now()
            s.save(update_fields=["last_sent_at", "updated_at"])
            done.append("sent the daily report")
    done += eod.run_email(now)
    from home import pulse

    done += pulse.run(now)  # the hourly store pulse by email, when the owner has it on
    DigestSettings.objects.filter(id=s.id).update(checked_at=timezone.now())
    return done


def email_report(to: str, text: str) -> str:
    """The daily report by email, in the same words as the WhatsApp one."""
    from django.utils.html import escape

    from core.context import current_tenant_id
    from messaging import email
    from tenancy.models import Tenant

    business = Tenant.objects.get(id=current_tenant_id()).name
    body = "".join(f'<p style="margin:0 0 10px;font-size:15px">{escape(line)}</p>' for line in text.split("\n") if line)
    return email.send(to, f"{business}: today's report", text, email.layout(business, "Today at a glance", body),
                      feature="email.transactional", module="home", from_name=business)
