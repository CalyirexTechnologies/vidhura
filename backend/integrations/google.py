"""Google Places (API "New"): find the business on Google while signing up, and keep its rating and reviews in view.

Every call is metered as a platform cost. The key stays on the server; the app only ever talks to our API.
"""

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

from core.india import GST_STATES
from metering.services import record_cost

log = logging.getLogger(__name__)

BASE = "https://places.googleapis.com/v1"
DETAILS_FIELDS = ("id,displayName,formattedAddress,addressComponents,location,nationalPhoneNumber,"
                  "internationalPhoneNumber,regularOpeningHours.weekdayDescriptions,googleMapsUri,rating,"
                  "userRatingCount,primaryType,types,websiteUri")
REVIEW_FIELDS = ",reviews.rating,reviews.text.text,reviews.originalText.text,reviews.relativePublishTimeDescription," \
                "reviews.publishTime,reviews.authorAttribution.displayName"

# Google place types -> our templates. "food" and "store" are too vague to decide on their own (a bakery and a
# grocery are both "food" and "store"), so they only count when nothing more specific matches.
CAFE = {"cafe", "coffee_shop", "bar", "meal_takeaway", "meal_delivery", "ice_cream_shop", "juice_shop", "tea_house",
        "sandwich_shop", "fast_food_restaurant", "food_court", "pub", "restaurant"}
BAKERY = {"bakery", "confectionery", "dessert_shop", "candy_store", "chocolate_shop", "donut_shop"}
SALON = {"beauty_salon", "hair_salon", "hair_care", "spa", "nail_salon", "barber_shop", "massage", "beautician",
         "skin_care_clinic", "makeup_artist", "tanning_studio", "wellness_center"}
GYM = {"gym", "fitness_center", "yoga_studio", "sports_club"}
BOUTIQUE = {"clothing_store", "shoe_store", "jewelry_store"}
RETAIL = {"store", "grocery_store", "grocery_or_supermarket", "supermarket", "convenience_store", "market", "pharmacy",
          "drugstore", "department_store", "liquor_store", "shopping_mall"}
# Checked most specific first: a clothes shop is also a "store", a bakery is also "food".
_SPECIFIC = (("salon", SALON), ("gym", GYM), ("bakery", BAKERY), ("boutique", BOUTIQUE))
_VAGUE = {"store", "food", "establishment", "point_of_interest"}
_STATE_CODES = {name.lower(): code for code, name in GST_STATES.items()}


class PlacesUnavailable(Exception):
    pass


def available() -> bool:
    return bool(settings.GOOGLE.get("PLACES_API_KEY"))


def _call(path: str, *, body: dict | None = None, fields: str | None = None, query: dict | None = None) -> dict:
    if not available():
        raise PlacesUnavailable("no key")
    url = f"{BASE}/{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
    headers = {"X-Goog-Api-Key": settings.GOOGLE["PLACES_API_KEY"], "Content-Type": "application/json"}
    if fields:
        headers["X-Goog-FieldMask"] = fields
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        log.warning("Google Places %s returned %s: %s", path, e.code, (e.read() or b"")[:300])
        raise PlacesUnavailable(f"google returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise PlacesUnavailable(str(e)) from None


def search(text: str, session: str = "") -> list[dict]:
    """Businesses on Google matching what's typed, in India."""
    text = text.strip()
    if len(text) < 3:
        return []
    body = {"input": text[:120], "includedRegionCodes": ["in"]}
    if session:
        body["sessionToken"] = session[:64]
    data = _call("places:autocomplete", body=body)
    record_cost(feature="google.places", module="tenancy", provider="google", sku="places.autocomplete",
                quantities={"requests": 1})
    out = []
    for s in data.get("suggestions", []):
        p = s.get("placePrediction")
        if not p:
            continue
        fmt = p.get("structuredFormat") or {}
        out.append({"place_id": p["placeId"], "name": (fmt.get("mainText") or {}).get("text") or p["text"]["text"],
                    "address": (fmt.get("secondaryText") or {}).get("text", "")})
    return out[:6]


def _match(kinds: set[str]) -> str | None:
    for key, group in _SPECIFIC:
        if kinds & group:
            return key
    if kinds & CAFE or any(k.endswith("_restaurant") for k in kinds):
        return "cafe"
    if kinds & RETAIL or any(k.endswith("_store") for k in kinds):
        return "retail"
    if "food" in kinds:
        return "cafe"
    return None


def suggest_template(primary: str, types: list[str]) -> str:
    """The template to suggest at sign-up. Google's primary type wins (a café that also bakes stays a café); the
    other types decide only when the primary one is missing or vague."""
    if primary and primary not in _VAGUE and (key := _match({primary})):
        return key
    return _match({primary, *types} - {""}) or "services"


def _address(d: dict) -> dict:
    parts = {}
    for c in d.get("addressComponents") or []:
        for t in c.get("types", []):
            parts.setdefault(t, c.get("longText", ""))
    city = parts.get("locality") or parts.get("administrative_area_level_3") or parts.get("administrative_area_level_2", "")
    state = parts.get("administrative_area_level_1", "")
    pincode = re.sub(r"\D", "", parts.get("postal_code", ""))[:6]
    # Line 1 and 2: the formatted address without the city, state, PIN and country at its end.
    tail = {x.lower() for x in (city, state, "india", f"{state} {pincode}".strip()) if x}
    bits = [b.strip() for b in (d.get("formattedAddress") or "").split(",")]
    while bits and (bits[-1].lower() in tail or re.fullmatch(r"[A-Za-z ]+ \d{6}", bits[-1] or "")):
        bits.pop()
    line1 = ", ".join(bits[:2])[:200]
    line2 = ", ".join(bits[2:])[:200]
    return {"address_line1": line1, "address_line2": line2, "city": city[:80], "pincode": pincode,
            "state_code": _STATE_CODES.get(state.lower(), "")}


def details(place_id: str, session: str = "", *, with_reviews: bool = False) -> dict:
    """Name, address, map pin, phone, hours and rating of one place; reviews too when asked."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,300}", place_id or ""):
        raise PlacesUnavailable("bad place id")
    query = {"languageCode": "en"}
    if session:
        query["sessionToken"] = session[:64]
    d = _call(f"places/{place_id}", fields=DETAILS_FIELDS + (REVIEW_FIELDS if with_reviews else ""), query=query)
    record_cost(feature="google.places", module="tenancy", provider="google",
                sku="places.details.atmosphere" if with_reviews else "places.details.enterprise",
                quantities={"requests": 1})
    loc = d.get("location") or {}
    out = {
        "place_id": d.get("id", place_id), "name": (d.get("displayName") or {}).get("text", ""),
        **_address(d),
        "latitude": round(loc["latitude"], 6) if "latitude" in loc else None,
        "longitude": round(loc["longitude"], 6) if "longitude" in loc else None,
        "phone": (d.get("internationalPhoneNumber") or d.get("nationalPhoneNumber") or "").replace(" ", "")[:20],
        "hours": (d.get("regularOpeningHours") or {}).get("weekdayDescriptions", []),
        "maps_url": d.get("googleMapsUri", ""), "website": d.get("websiteUri", ""),
        "rating": d.get("rating"), "rating_count": d.get("userRatingCount") or 0,
        "primary_type": d.get("primaryType", ""),
        "suggested_template": suggest_template(d.get("primaryType", ""), d.get("types") or []),
    }
    if with_reviews:
        out["reviews"] = [{
            "rating": r.get("rating"), "when": r.get("relativePublishTimeDescription", ""),
            "published_at": r.get("publishTime", ""),
            "author": ((r.get("authorAttribution") or {}).get("displayName") or "").split(" ")[0],
            "text": ((r.get("text") or r.get("originalText") or {}).get("text") or "")[:1200],
        } for r in d.get("reviews") or []]
    return out
