"""The 'Rate your visit' link on every bill, and what the owner sees from it."""

from datetime import timedelta

from django.core import signing
from django.db.models import Avg, Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record

from .models import Feedback

SALT = "vidhura.feedback"
MAX_AGE = 60 * 60 * 24 * 45  # a bill's link works for 45 days


def link_token(order) -> str:
    return signing.dumps({"t": str(order.tenant_id), "o": str(order.id)}, salt=SALT, compress=True)


def read_token(token: str) -> dict:
    try:
        return signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature:
        raise ValidationError({"detail": "This link has expired or isn't right."}) from None


def google_review_url(location) -> str:
    place = getattr(location, "google_place", None) if location else None
    if place is None:
        return ""
    if place.place_id.startswith("demo-"):
        return place.maps_url
    return f"https://search.google.com/local/writereview?placeid={place.place_id}"


def public_view(order) -> dict:
    """What the customer's page shows: the business, the visit, and whether they already said something."""
    from tenancy.models import Tenant

    tenant = Tenant.objects.filter(id=order.tenant_id).first()
    existing = Feedback.objects.filter(order=order).first()
    return {
        "business": tenant.name if tenant else "", "location": order.location.name,
        "visit_on": timezone.localtime(order.paid_at or order.created_at).date().isoformat(),
        "items": [li.name for li in order.lines.all()[:6]],
        "first_name": (order.customer_name or "").split(" ")[0],
        "submitted": bool(existing), "rating": existing.rating if existing else None,
        "google_url": google_review_url(order.location) if existing and existing.rating >= 4 else "",
    }


def submit(order, rating: int, comment: str) -> Feedback:
    if order.status != "paid":
        raise ValidationError({"detail": "This bill isn't paid."})
    if not 1 <= rating <= 5:
        raise ValidationError({"rating": "Pick 1 to 5 stars."})
    fb, created = Feedback.objects.get_or_create(order=order, defaults={
        "customer_id": order.customer_id, "location_id": order.location_id, "rating": rating,
        "comment": comment.strip()[:1000]})
    if not created:  # changed their mind within the link's life
        fb.rating, fb.comment = rating, comment.strip()[:1000]
        fb.status = Feedback.Status.NEW
        fb.save(update_fields=["rating", "comment", "status", "updated_at"])
    if rating <= 3:
        record("feedback.unhappy", entity=fb, summary=f"{rating}★ on bill {order.bill_number}: {comment[:120]}")
    return fb


def summary(days: int = 30, location_ids=None) -> dict:
    since = timezone.now() - timedelta(days=days)
    qs = Feedback.objects.filter(created_at__gte=since)
    if location_ids is not None:
        qs = qs.filter(location_id__in=location_ids)
    agg = qs.aggregate(n=Count("id"), avg=Avg("rating"), happy=Count("id", filter=Q(rating__gte=4)),
                       google=Count("id", filter=Q(went_to_google=True)))
    unhappy = qs.filter(rating__lte=3).exclude(status=Feedback.Status.RESOLVED).select_related("customer", "order")[:10]
    return {
        "days": days, "responses": agg["n"], "average": round(agg["avg"], 2) if agg["avg"] else None,
        "happy_pct": round(agg["happy"] * 100 / agg["n"], 1) if agg["n"] else None,
        "sent_to_google": agg["google"],
        "by_stars": {s: qs.filter(rating=s).count() for s in range(1, 6)},
        "to_fix": [{"id": str(f.id), "rating": f.rating, "comment": f.comment, "at": f.created_at,
                    "customer": f.customer.name if f.customer_id else "", "bill": f.order.bill_number if f.order_id else ""}
                   for f in unhappy],
        "recent_comments": [{"rating": f.rating, "comment": f.comment, "at": f.created_at}
                            for f in qs.exclude(comment="")[:8]],
    }
