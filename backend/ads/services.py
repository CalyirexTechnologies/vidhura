"""Choosing which ad shows, counting views, and what partner ads earn."""

from datetime import date

from django.core.cache import cache
from django.db.models import F, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record

from .models import CATEGORIES, SLOTS, Ad, AdSettings, AdStat


def settings_() -> AdSettings:
    return AdSettings.objects.first() or AdSettings.objects.create()


def live(slot: str):
    s = settings_()
    if not s.enabled:
        return Ad.objects.none()
    today = timezone.localdate()
    qs = Ad.objects.filter(status=Ad.Status.LIVE).filter(Q(starts_on__isnull=True) | Q(starts_on__lte=today)).filter(
        Q(ends_on__isnull=True) | Q(ends_on__gte=today))
    if not s.partners:
        qs = qs.filter(kind=Ad.Kind.OWN)
    if s.blocked:  # blocked categories are about partners; your own promotions always show
        qs = qs.exclude(Q(category__in=s.blocked) & Q(kind=Ad.Kind.PARTNER))
    return [a for a in qs.order_by("created_at") if slot in (a.slots or [])]


def pick(slot: str, seed: int = 0) -> Ad | None:
    """Rotate through the live ads for a place (the same bill always shows the same ad)."""
    ads = live(slot)
    return ads[seed % len(ads)] if ads else None


def count_view(ad: Ad | None, slot: str) -> None:
    if ad is None:
        return
    stat, _ = AdStat.objects.get_or_create(ad=ad, day=timezone.localdate(), slot=slot)
    AdStat.objects.filter(id=stat.id).update(views=F("views") + 1)


def brief(ad: Ad | None) -> dict | None:
    if ad is None:
        return None
    return {"id": str(ad.id), "kind": ad.kind, "advertiser": ad.advertiser, "title": ad.title, "body": ad.body,
            "cta": ad.cta, "code": ad.code, "url": ad.url, "image_url": ad.image.url if ad.image else ""}


def validate(data: dict) -> None:
    bad = [s for s in data.get("slots") or [] if s not in SLOTS]
    if bad or not data.get("slots"):
        raise ValidationError({"slots": "Pick where it shows: customer screen, bill, or both."})
    if data.get("category") and data["category"] not in CATEGORIES:
        raise ValidationError({"category": "Pick a category."})


def decide(ad: Ad, approve: bool, membership) -> Ad:
    if ad.status != Ad.Status.PENDING:
        raise ValidationError({"detail": "This ad was already decided."})
    ad.status = Ad.Status.LIVE if approve else Ad.Status.REJECTED
    ad.decided_by, ad.decided_at = membership, timezone.now()
    ad.save(update_fields=["status", "decided_by", "decided_at", "updated_at"])
    record("ads.approved" if approve else "ads.rejected", entity=ad,
           summary=f"{ad.advertiser or 'Ad'}: {ad.title} {'approved' if approve else 'turned down'}")
    return ad


def earnings(ad: Ad, start: date, end: date) -> int:
    """What a partner ad earned in the period, in paise."""
    if ad.kind != Ad.Kind.PARTNER or ad.pay == Ad.Pay.FREE:
        return 0
    if ad.pay == Ad.Pay.PER_1000_VIEWS:
        views = ad.stats.filter(day__gte=start, day__lte=end).aggregate(v=Sum("views"))["v"] or 0
        return views * ad.rate_paise // 1000
    first = max(start, ad.starts_on or timezone.localtime(ad.created_at).date())
    last = min(end, ad.ends_on or end, timezone.localdate())
    if last < first or ad.status not in (Ad.Status.LIVE, Ad.Status.PAUSED):
        return 0
    return ad.rate_paise * ((last - first).days + 1) // 30


def overview() -> dict:
    today = timezone.localdate()
    month_start = today.replace(day=1)
    ads = list(Ad.objects.all())
    rows = []
    for a in ads:
        views = a.stats.filter(day__gte=month_start).aggregate(v=Sum("views"))["v"] or 0
        rows.append({"id": str(a.id), "title": a.title, "kind": a.kind, "advertiser": a.advertiser,
                     "status": a.status, "views_month": views, "earned_month_paise": earnings(a, month_start, today)})
    by_slot = {s: AdStat.objects.filter(day__gte=month_start, slot=s).aggregate(v=Sum("views"))["v"] or 0
               for s in SLOTS}
    return {"live": sum(1 for a in ads if a.status == Ad.Status.LIVE),
            "pending": sum(1 for a in ads if a.status == Ad.Status.PENDING),
            "views_month": sum(by_slot.values()), "views_by_slot": by_slot,
            "earned_month_paise": sum(r["earned_month_paise"] for r in rows), "ads": rows}


# ---- the customer screen: what the till is showing, relayed to the screen facing the customer --------------------

def _key(tenant_id, location_id) -> str:
    return f"display:{tenant_id}:{location_id}"


def push_state(tenant_id, location_id, state: dict) -> None:
    cache.set(_key(tenant_id, location_id), {**state, "at": timezone.now().isoformat()}, 60 * 30)


def screen(tenant_id, location_id, tick: int = 0) -> dict:
    """What the customer screen shows now: the bill being made (if any) and an ad, rotating every few seconds."""
    state = cache.get(_key(tenant_id, location_id)) or {}
    ad = pick("customer_screen", tick)
    seen_key = f"display-tick:{tenant_id}:{location_id}"
    if cache.get(seen_key) != tick:  # one view per ad shown, not per poll
        cache.set(seen_key, tick, 60 * 30)
        count_view(ad, "customer_screen")
    return {"bill": state.get("bill"), "message": state.get("message", ""), "ad": brief(ad)}
