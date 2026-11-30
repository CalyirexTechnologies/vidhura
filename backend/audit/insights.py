"""Reading the audit log: which module an entry belongs to, which entries are risky, and unusual patterns
("Deepa cancelled 4 bills today; usually none", "Ravi used 64 credits today; usually about 8 a day")."""

from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from .models import AuditLog

MODULES = [  # (key, label, action prefixes)
    ("billing", "Billing", ("sale.", "kitchen.", "drawer.", "shift.closed")),
    ("menu", "Menu", ("catalog.",)),
    ("stock", "Stock", ("inventory.",)),
    ("expenses", "Expenses", ("money.",)),
    ("credits", "Credits", ("credits.",)),
    ("team", "Team", ("member.", "role.", "people.", "leave.", "shift.", "attendance.", "pay.")),
    ("customers", "Customers", ("customer.", "loyalty.", "feedback.")),
    ("marketing", "Marketing", ("marketing.",)),
    ("floor", "Tables & tasks", ("resource.", "floor.", "task.", "checklist.", "camera.")),
    ("ai", "Vidhura AI", ("ai.",)),
    ("settings", "Settings", ("business.", "module.", "device.", "sales.settings", "location.", "home.")),
]

# action -> why it is worth a look
RISKY = {
    "sale.voided": "Bill cancelled",
    "sale.line_cancelled": "Food taken off after the kitchen had it",
    "sale.refunded": "Refund",
    "sale.refund_requested": "Refund asked for",
    "catalog.price_changed": "Price changed",
    "catalog.bulk_change": "Many items changed at once",
    "inventory.purchase_reversed": "Stock purchase reversed",
    "inventory.stock_adjusted": "Stock adjusted by hand",
    "inventory.count_finished": "Stock count with differences",
    "money.expense_void": "Expense cancelled",
    "resource.override": "Cleaning skipped",
    "customer.khata_written_off": "Udhaar written off",
    "customer.credit_override": "Udhaar limit overridden",
    "loyalty.adjusted": "Points changed by hand",
    "role.changed": "Role permissions changed",
    "member.role_changed": "Someone's role changed",
    "member.removed": "Team member removed",
    "module.switched": "Module switched on or off",
    "sales.settings_changed": "Billing settings changed",
    "drawer.closed": "Drawer closed",
}
BIG_DISCOUNT_PAISE = 50_000  # a ₹500+ discount on one bill is worth a look

# Credits: a person's day is worth a look at 20+ credits and 3x their usual day; the business's day at a quarter of
# the month's allowance (or, with no allowance, of what was left at the start of the day).
CREDIT_SPIKE_MIN_MILLI = 20_000
CREDIT_SPIKE_TIMES = 3
CREDIT_DAY_SHARE = 0.25
AUTOMATIC = "Vidhura (automatic)"


def module_of(action: str) -> str:
    for key, _, prefixes in MODULES:
        if action.startswith(prefixes):
            return key
    return "other"


def risk_of(entry: AuditLog) -> str:
    if entry.action == "sale.paid":
        off = (entry.after or {}).get("discount_paise") or 0
        return f"Discount ₹{off / 100:,.0f}" if off >= BIG_DISCOUNT_PAISE else ""
    if entry.action == "drawer.closed":
        a = entry.after or {}
        short = (a.get("expected_paise") or 0) - (a.get("counted_paise") or 0) if a.get("counted_paise") is not None else 0
        return f"Cash short ₹{short / 100:,.0f}" if short > 100 else ""
    return RISKY.get(entry.action, "")


def risky_q() -> Q:
    return (Q(action__in=[a for a in RISKY if a != "drawer.closed"])
            | Q(action="sale.paid", after__discount_paise__gte=BIG_DISCOUNT_PAISE))


def module_q(key: str) -> Q:
    for k, _, prefixes in MODULES:
        if k == key:
            q = Q()
            for p in prefixes:
                q |= Q(action__startswith=p)
            return q
    return Q(pk__in=[])


def unusual(days: int = 30, today=None) -> list[dict]:
    """People doing a risky thing today far more than they usually do (3 or more, and 3x their daily average)."""
    today = today or timezone.localdate()
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()), tz)
    since = start - timedelta(days=days)
    risky = AuditLog.objects.filter(risky_q())
    now_rows = risky.filter(created_at__gte=start).values("membership_id", "actor_label", "action").annotate(n=Count("id"))
    out = []
    for r in now_rows:
        if r["n"] < 3:
            continue
        before = risky.filter(created_at__gte=since, created_at__lt=start, action=r["action"],
                              membership_id=r["membership_id"]).count()
        usual = before / days
        if r["n"] >= 3 * max(usual, 0.34):
            label = RISKY.get(r["action"], "Big discounts" if r["action"] == "sale.paid" else r["action"]).lower()
            out.append({"person": r["actor_label"], "membership_id": str(r["membership_id"] or ""),
                        "action": r["action"], "today": r["n"], "usual_per_day": round(usual, 1),
                        "text": f"{r['actor_label']}: {r['n']} × {label} today (usually "
                                f"{'none' if usual < 0.1 else f'about {usual:.0f} a day' if usual >= 1 else 'rarely'})"})
    return sorted(out, key=lambda x: -x["today"])


def summary(days: int = 7) -> dict:
    since = timezone.now() - timedelta(days=days)
    risky = AuditLog.objects.filter(risky_q(), created_at__gte=since)
    by_person = list(risky.values("membership_id", "actor_label").annotate(n=Count("id")).order_by("-n")[:8])
    by_kind = {}
    for e in risky.only("action", "after"):
        reason = risk_of(e)
        if reason:
            key = reason.split(" ₹")[0]
            by_kind[key] = by_kind.get(key, 0) + 1
    return {"days": days, "risky": risky.count(),
            "by_person": [{"person": r["actor_label"], "count": r["n"],
                           "membership_id": str(r["membership_id"] or "")} for r in by_person],
            "by_kind": [{"kind": k, "count": v} for k, v in sorted(by_kind.items(), key=lambda kv: -kv[1])],
            "unusual_today": unusual() + credit_spikes(),
            "credits_today": [{**r, "day": r["day"].isoformat(), "credits": float(r["credits"])}
                              for r in credits_by_day(timezone.localdate(), timezone.localdate())]}


# ---- credits ----------------------------------------------------------------------------------------------------------

def _day_start(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min), timezone.get_current_timezone())


def _names(ids) -> dict:
    from metering.usage import names

    return names(ids)


def credits_by_day(since: date, until: date, person: str = "") -> list[dict]:
    """Credits each person used each day, newest day first; Vidhura's own jobs are a line of their own."""
    from metering.credits import to_credits, value_paise
    from metering.models import CreditEntry

    used = CreditEntry.objects.filter(kind="consume", created_at__gte=_day_start(since),
                                      created_at__lt=_day_start(until + timedelta(days=1)))
    if person:
        used = used.filter(cost_event__membership_id=person)
    rows = list(used.annotate(day=TruncDate("created_at", tzinfo=timezone.get_current_timezone()))
                .values("day", "cost_event__membership_id").annotate(milli=Sum("amount_milli")))
    names = _names(r["cost_event__membership_id"] for r in rows)
    out = [{"day": r["day"], "membership_id": str(r["cost_event__membership_id"] or ""),
            "person": names.get(r["cost_event__membership_id"], "") if r["cost_event__membership_id"] else AUTOMATIC,
            "automatic": not r["cost_event__membership_id"],
            "credits": to_credits(-r["milli"]), "value_paise": value_paise(-r["milli"])} for r in rows]
    return sorted(out, key=lambda r: (-r["day"].toordinal(), -r["credits"]))


def credit_spikes(days: int = 30, today=None) -> list[dict]:
    """Credit use worth a look today: someone using far more than their usual day, or the business using a big share
    of its month in one day. Read from the credit ledger itself, so a use is never counted twice."""
    from metering.credits import to_credits, value_paise
    from metering.models import CreditAccount, CreditEntry

    today = today or timezone.localdate()
    start = _day_start(today)
    since = start - timedelta(days=days)
    consumed = CreditEntry.objects.filter(kind="consume")
    now_rows = list(consumed.filter(created_at__gte=start, created_at__lt=start + timedelta(days=1))
                    .values("cost_event__membership_id").annotate(milli=Sum("amount_milli")))
    names = _names(r["cost_event__membership_id"] for r in now_rows)
    out = []
    total = 0
    for r in now_rows:
        mid = r["cost_event__membership_id"]
        milli = -(r["milli"] or 0)
        total += milli
        if milli < CREDIT_SPIKE_MIN_MILLI:
            continue
        who = Q(cost_event__membership_id=mid) if mid else Q(cost_event__isnull=True) | Q(cost_event__membership_id=None)
        before = -(consumed.filter(who, created_at__gte=since, created_at__lt=start)
                   .aggregate(m=Sum("amount_milli"))["m"] or 0)
        usual = before / days
        if milli < CREDIT_SPIKE_TIMES * usual:
            continue
        person = names.get(mid, "Someone") if mid else AUTOMATIC
        credits, usual_credits = float(to_credits(milli)), round(usual / 1000, 1)
        usual_text = "none" if usual_credits < 0.1 else f"about {usual_credits:g} a day"
        out.append({"person": person, "membership_id": str(mid or ""), "action": "credits.used", "kind": "credits_spike",
                    "module": "credits", "today": round(credits, 1), "usual_per_day": usual_credits,
                    "value_paise": value_paise(milli),
                    "text": f"{person}: {credits:,.1f} credits used today (usually {usual_text})"})

    account = CreditAccount.objects.first()
    if account and total >= CREDIT_SPIKE_MIN_MILLI:
        basis, base = "allowance", account.monthly_allowance_milli
        if base <= 0:  # no monthly allowance: what the business had when the day began
            added = CreditEntry.objects.filter(created_at__gte=start, amount_milli__gt=0).aggregate(
                m=Sum("amount_milli"))["m"] or 0
            basis, base = "balance", account.balance_milli + total - added
        if base > 0 and total >= CREDIT_DAY_SHARE * base:
            share = round(total * 100 / base)
            of = "this month's allowance" if basis == "allowance" else "the credits there were this morning"
            out.append({"person": "", "membership_id": "", "action": "credits.used", "kind": "credits_share",
                        "module": "credits", "basis": basis, "share_pct": share,
                        "today": round(float(to_credits(total)), 1), "usual_per_day": 0, "value_paise": value_paise(total),
                        "text": f"{to_credits(total):,.1f} credits used today: {share}% of {of}"})
    return sorted(out, key=lambda x: -x["today"])
