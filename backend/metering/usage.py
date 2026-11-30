"""The itemised credit log on Settings → Credits & usage: every credit that went out or came in, newest first.

Each use shows who it was for (the person behind the request, or nobody when Vidhura did it by itself, such as the
WhatsApp offer drip) and what it is worth at the pack price. Purchases and grants show as credits added.
"""

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import credits
from .models import CreditEntry, CreditPurchase

AUTO = "auto"  # person filter: uses with nobody behind them (automatic jobs)
ADDED = "added"  # feature filter: credits that came in (bought, given, refunded)
PAGE_SIZE = 25

ADDED_LABELS = {
    "purchase": "Credits bought",
    "grant": "Credits given",
    "refund": "Credits refunded",
    "adjust": "Correction",
    "expire": "Credits expired",
}


def period(since: str | None, until: str | None) -> tuple[date, date]:
    """The dates asked for; this month so far when none are given."""
    today = timezone.localdate()
    try:
        start = date.fromisoformat(since) if since else today.replace(day=1)
        end = date.fromisoformat(until) if until else today
    except ValueError:
        raise ValidationError({"since": "Use dates like 2026-11-01."}) from None
    return (end, start) if end < start else (start, end)


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    tz = timezone.get_current_timezone()
    return timezone.make_aware(datetime.combine(start, time.min), tz), timezone.make_aware(datetime.combine(end, time.max), tz)


def entries(start: date, end: date, person: str = "", feature: str = ""):
    lo, hi = _bounds(start, end)
    qs = CreditEntry.objects.filter(created_at__gte=lo, created_at__lte=hi)
    if person == AUTO:
        qs = qs.filter(kind="consume").filter(Q(cost_event__isnull=True) | Q(cost_event__membership_id__isnull=True))
    elif person:
        try:
            uuid.UUID(person)
        except ValueError:
            raise ValidationError({"person": "Pick someone from the list."}) from None
        qs = qs.filter(kind="consume", cost_event__membership_id=person)
    if feature == ADDED:
        qs = qs.filter(amount_milli__gt=0)
    elif feature:
        qs = qs.filter(feature=feature)
    return qs.select_related("cost_event").order_by("-created_at", "-id")


def totals(qs) -> dict:
    agg = qs.aggregate(used=Sum("amount_milli", filter=Q(amount_milli__lt=0)), added=Sum("amount_milli", filter=Q(amount_milli__gt=0)))
    used, added = -(agg["used"] or 0), agg["added"] or 0
    return {"used": credits.to_credits(used), "used_value_paise": credits.value_paise(used),
            "added": credits.to_credits(added)}


def names(ids) -> dict:
    """Membership id -> the person's name, for the people in a page of rows."""
    from tenancy.models import Membership

    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {m.id: (m.user.name if m.user_id else "") or m.title or "Someone"
            for m in Membership.objects.filter(id__in=ids).select_related("user")}


def _buyers(rows: list) -> dict:
    """Purchase entry id -> who bought the pack (the ledger entry lands a moment before the purchase is marked)."""
    bought = [e for e in rows if e.kind == "purchase"]
    if not bought:
        return {}
    slack = timedelta(minutes=2)
    lo, hi = min(e.created_at for e in bought) - slack, max(e.created_at for e in bought) + slack
    purchases = list(CreditPurchase.objects.filter(credited_at__gte=lo, credited_at__lte=hi).exclude(created_by=None))
    out = {}
    for e in bought:
        near = [p for p in purchases if p.credits * 1000 == e.amount_milli and abs(p.credited_at - e.created_at) <= slack]
        if near:
            out[e.id] = min(near, key=lambda p: abs(p.credited_at - e.created_at)).created_by_id
    return out


def what(e: CreditEntry) -> str:
    if e.kind == "consume":
        return credits.USE_LABELS.get(e.feature, e.feature)
    return ADDED_LABELS.get(e.kind, e.kind)


def rows(page: list) -> list[dict]:
    buyers = _buyers(page)
    who = {e.id: (e.cost_event.membership_id if e.cost_event_id else None) for e in page if e.kind == "consume"}
    who.update(buyers)
    people = names(who.values())
    out = []
    for e in page:
        mid = who.get(e.id)
        out.append({
            "id": e.id, "at": e.created_at, "kind": e.kind, "feature": e.feature, "what": what(e), "note": e.note,
            "membership_id": str(mid) if mid else "", "who": people.get(mid, ""),
            # Nobody asked for it: Vidhura's own jobs (offer drip, morning brief) and the welcome credits.
            "automatic": mid is None and e.kind in ("consume", "grant", "expire"),
            "credits": credits.to_credits(e.amount_milli), "value_paise": credits.value_paise(e.amount_milli),
            "balance_after": credits.to_credits(e.balance_after_milli), "simulated": e.simulated,
        })
    return out


def people_options() -> list[dict]:
    """Everyone who has used credits, for the filter."""
    ids = set(CreditEntry.objects.filter(kind="consume").exclude(cost_event__membership_id=None)
              .values_list("cost_event__membership_id", flat=True).distinct())
    return sorted(({"key": str(k), "label": v} for k, v in names(ids).items()), key=lambda p: p["label"].lower())


def feature_options() -> list[dict]:
    return [{"key": f, "label": credits.USE_LABELS.get(f, f)} for f in credits.CREDIT_RATES] + [
        {"key": ADDED, "label": "Credits added"}]


def page(params) -> dict:
    start, end = period(params.get("since"), params.get("until"))
    qs = entries(start, end, params.get("person") or "", params.get("feature") or "")
    count = qs.count()
    pages = max(1, -(-count // PAGE_SIZE))
    try:
        n = min(max(1, int(params.get("page") or 1)), pages)
    except ValueError:
        n = 1
    return {"since": start, "until": end, "count": count, "page": n, "pages": pages,
            "results": rows(list(qs[(n - 1) * PAGE_SIZE:n * PAGE_SIZE])), "totals": totals(qs),
            "people": people_options(), "features": feature_options(),
            "paise_per_credit": credits.paise_per_credit().quantize(Decimal("0.01"))}
