"""Vidhura's own numbers, for platform staff only (spec §18): in a month, what each business really cost us
(provider bills) against the credits it was charged, and the margin between them.

Everything here reads through the read-only `platform` DB role, the one path that can see across businesses; the
app's own role is held inside one business by row-level security. Dry runs (simulated events) are left out of both
sides: nothing was paid for them.
"""

from datetime import date, datetime, time
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import credits
from .models import CostEvent, CreditEntry

DB = "platform"


def month_of(key: str | None) -> date:
    """'2026-11' -> 1 Nov 2026; this month when none is given."""
    if not key:
        return timezone.localdate().replace(day=1)
    try:
        year, month = (int(x) for x in key.split("-"))
        return date(year, month, 1)
    except ValueError:
        raise ValidationError({"month": "Use a month like 2026-11."}) from None


def _next(first: date) -> date:
    return date(first.year + first.month // 12, first.month % 12 + 1, 1)


def recent_months(n: int = 12) -> list[str]:
    first = timezone.localdate().replace(day=1)
    out = []
    for _ in range(n):
        out.append(f"{first.year}-{first.month:02d}")
        first = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1)
    return out


def _pct(part: int, whole: int) -> float | None:
    return round(part * 100 / whole, 1) if whole else None


def _bucket(name: str = "", template: str = "", tenant_id=None) -> dict:
    return {"tenant_id": str(tenant_id) if tenant_id else "", "name": name, "template": template, "cost_paise": 0,
            "events": 0, "credits_milli": 0, "providers": {}, "features": {}}


def _add_cost(b: dict, provider: str, feature: str, paise: int, n: int) -> None:
    b["cost_paise"] += paise
    b["events"] += n
    prov = b["providers"].setdefault(provider, {"provider": provider, "cost_paise": 0, "events": 0})
    prov["cost_paise"] += paise
    prov["events"] += n
    f = _feature(b, feature)
    f["cost_paise"] += paise
    f["events"] += n


def _feature(b: dict, key: str) -> dict:
    return b["features"].setdefault(key, {"feature": key, "label": credits.FEATURE_LABELS.get(key, key),
                                          "billable": credits.is_billable(key), "cost_paise": 0, "events": 0,
                                          "credits_milli": 0})


def _finish(b: dict) -> dict:
    """Credits in milli -> credits and their rupee value, margin, and the splits as sorted lists."""
    for f in b["features"].values():
        milli = f.pop("credits_milli")
        f["credits"] = credits.to_credits(milli)
        f["credits_value_paise"] = credits.value_paise(milli)
        f["margin_paise"] = f["credits_value_paise"] - f["cost_paise"]
    milli = b.pop("credits_milli")
    value = credits.value_paise(milli)
    b.update({
        "credits": credits.to_credits(milli), "credits_value_paise": value, "margin_paise": value - b["cost_paise"],
        "margin_pct": _pct(value - b["cost_paise"], value),
        "by_provider": sorted(b.pop("providers").values(), key=lambda x: -x["cost_paise"]),
        "by_feature": sorted(b.pop("features").values(), key=lambda x: (-x["cost_paise"], -x["credits_value_paise"])),
    })
    return b


def costs(month: str | None = None) -> dict:
    from tenancy.models import Tenant

    first = month_of(month)
    tz = timezone.get_current_timezone()
    period = Q(created_at__gte=timezone.make_aware(datetime.combine(first, time.min), tz),
               created_at__lt=timezone.make_aware(datetime.combine(_next(first), time.min), tz))
    events = CostEvent.objects.using(DB).filter(period)
    real = events.filter(simulated=False)
    used = CreditEntry.all_objects.using(DB).filter(period, kind="consume", simulated=False)

    names = {t: (n, tpl) for t, n, tpl in Tenant.objects.using(DB).values_list("id", "name", "template")}
    businesses: dict = {}

    def business(tenant_id) -> dict:
        if tenant_id not in businesses:
            name, template = names.get(tenant_id, ("Unknown business", ""))
            businesses[tenant_id] = _bucket(name, template, tenant_id)
        return businesses[tenant_id]

    platform = _bucket("Not tied to a business")  # sign-in codes, place search before a business exists
    for r in real.values("tenant_id", "provider", "feature").annotate(p=Sum("cost_inr_paise"), n=Count("id")):
        _add_cost(business(r["tenant_id"]) if r["tenant_id"] else platform, r["provider"], r["feature"], r["p"] or 0,
                  r["n"])
    for r in used.values("tenant_id", "feature").annotate(m=Sum("amount_milli")):
        b = business(r["tenant_id"])
        b["credits_milli"] += -(r["m"] or 0)
        _feature(b, r["feature"])["credits_milli"] += -(r["m"] or 0)

    rows = sorted((_finish(b) for b in businesses.values()), key=lambda b: (-b["cost_paise"], -b["credits_value_paise"]))
    platform = _finish(platform)
    cost_all = sum(b["cost_paise"] for b in rows) + platform["cost_paise"]
    milli_all = -(used.aggregate(m=Sum("amount_milli"))["m"] or 0)
    value_all = credits.value_paise(milli_all)
    by_provider = [{"provider": p, "cost_paise": c or 0, "events": n} for p, c, n in
                   real.values_list("provider").annotate(c=Sum("cost_inr_paise"), n=Count("id")).order_by("-c")]
    return {
        "month": f"{first.year}-{first.month:02d}",
        "months": recent_months(),
        "paise_per_credit": credits.paise_per_credit().quantize(Decimal("0.01")),
        "totals": {"cost_paise": cost_all, "credits": credits.to_credits(milli_all), "credits_value_paise": value_all,
                   "margin_paise": value_all - cost_all, "margin_pct": _pct(value_all - cost_all, value_all),
                   "events": real.count()},
        "by_provider": by_provider,
        "businesses": rows,
        "platform": platform,
        "simulated_events": events.filter(simulated=True).count(),
        "estimated_paise": real.filter(price_verified=False).aggregate(p=Sum("cost_inr_paise"))["p"] or 0,
        "unpriced": [{"provider": p, "sku": s, "events": n} for p, s, n in
                     real.filter(price_version="unpriced").values_list("provider", "sku").annotate(n=Count("id"))],
    }
