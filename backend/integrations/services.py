"""Linking a location to its Google listing and keeping the rating and reviews fresh."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from audit.services import record

from . import google
from .models import GooglePlace

REFRESH_AFTER = timedelta(hours=12)


def link(location, place_id: str, *, fill_location: bool = True) -> GooglePlace:
    """Connect a location to a Google place; fill in what the location doesn't have yet (pin, phone, address)."""
    d = google.details(place_id, with_reviews=True)
    place, _ = GooglePlace.objects.get_or_create(location=location, defaults={"place_id": d["place_id"]})
    _apply(place, d)
    if fill_location:
        changed = []
        for field in ("latitude", "longitude", "phone", "address_line1", "address_line2", "pincode"):
            if not getattr(location, field) and d.get(field):
                setattr(location, field, Decimal(str(d[field])) if field in ("latitude", "longitude") else d[field])
                changed.append(field)
        if changed:
            location.save(update_fields=[*changed, "updated_at"])
    record("integrations.google_linked", entity=location, summary=f"{location.name} linked to Google ({d['name']})")
    return place


def _apply(place: GooglePlace, d: dict) -> None:
    if place.rating is not None:
        place.previous_rating, place.previous_count = place.rating, place.rating_count
    place.place_id = d["place_id"]
    place.name = d["name"][:200]
    place.maps_url = d["maps_url"][:500]
    place.rating = Decimal(str(d["rating"])).quantize(Decimal("0.1")) if d.get("rating") is not None else None
    place.rating_count = d.get("rating_count") or 0
    place.reviews = d.get("reviews") or []
    place.hours = d.get("hours") or []
    place.fetched_at = timezone.now()
    place.save()


def refresh(place: GooglePlace, force: bool = False) -> GooglePlace:
    if place.place_id.startswith("demo-"):  # sample listing for a fictional demo business: never fetched
        return place
    if not force and place.fetched_at and timezone.now() - place.fetched_at < REFRESH_AFTER:
        return place
    try:
        _apply(place, google.details(place.place_id, with_reviews=True))
    except google.PlacesUnavailable:
        pass  # keep showing what we have
    return place


def summary(location_ids=None, *, refresh_stale: bool = True) -> list[dict]:
    """Rating, change since last check, and recent reviews for each linked location (what Home and the AI read)."""
    places = GooglePlace.objects.select_related("location")
    if location_ids is not None:
        places = places.filter(location_id__in=location_ids)
    out = []
    for p in places:
        if refresh_stale and google.available():
            refresh(p)
        reviews = sorted(p.reviews, key=lambda r: r.get("published_at", ""), reverse=True)
        out.append({
            "location": p.location.name, "location_id": str(p.location_id), "name": p.name, "maps_url": p.maps_url,
            "rating": float(p.rating) if p.rating is not None else None, "rating_count": p.rating_count,
            "rating_change": float(p.rating - p.previous_rating) if p.rating is not None and p.previous_rating else None,
            "new_ratings": p.rating_count - p.previous_count if p.previous_count is not None else None,
            "reviews": reviews, "low_reviews": [r for r in reviews if (r.get("rating") or 5) <= 2],
            "fetched_at": p.fetched_at,
        })
    return out
