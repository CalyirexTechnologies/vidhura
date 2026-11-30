"""Google Places: find the business while signing up, link it, and read its rating and reviews."""

import pytest

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db

DETAILS = {
    "id": "ChIJtestplace0001", "displayName": {"text": "Morning Brew Cafe"},
    "formattedAddress": "12, 80 Feet Rd, Indiranagar, Bengaluru, Karnataka 560038, India",
    "addressComponents": [
        {"longText": "Bengaluru", "types": ["locality", "political"]},
        {"longText": "Karnataka", "types": ["administrative_area_level_1", "political"]},
        {"longText": "560038", "types": ["postal_code"]},
    ],
    "location": {"latitude": 12.9784123, "longitude": 77.6408456},
    "internationalPhoneNumber": "+91 80 4123 4567", "googleMapsUri": "https://maps.google.com/?cid=1",
    "regularOpeningHours": {"weekdayDescriptions": ["Monday: 7:00 AM – 10:00 PM"]},
    "rating": 4.3, "userRatingCount": 812, "primaryType": "cafe", "types": ["cafe", "food"],
    "reviews": [
        {"rating": 5, "text": {"text": "Best filter coffee"}, "relativePublishTimeDescription": "a week ago",
         "publishTime": "2026-11-14T10:00:00Z", "authorAttribution": {"displayName": "Anita Rao"}},
        {"rating": 2, "text": {"text": "Waited 25 minutes for a dosa"}, "relativePublishTimeDescription": "2 days ago",
         "publishTime": "2026-11-19T10:00:00Z", "authorAttribution": {"displayName": "Vikram S"}},
    ],
}


@pytest.fixture
def places(settings, monkeypatch):
    from integrations import google

    settings.GOOGLE = {"PLACES_API_KEY": "test-key"}
    calls = []

    def fake(path, *, body=None, fields=None, query=None):
        calls.append((path, body, fields))
        if path == "places:autocomplete":
            return {"suggestions": [{"placePrediction": {"placeId": "ChIJtestplace0001", "text": {"text": "x"},
                                                         "structuredFormat": {"mainText": {"text": "Morning Brew Cafe"},
                                                                              "secondaryText": {"text": "Indiranagar"}}}}]}
        return DETAILS

    monkeypatch.setattr(google, "_call", fake)
    return calls


def test_sign_up_finds_the_business_on_google_and_fills_it_in(api, make_user, places):
    from metering.models import CostEvent

    person = make_user("Meera")
    client = api(person)
    found = client.get("/api/integrations/google/places/?q=morning brew&session=s1").json()
    assert found["results"][0] == {"place_id": "ChIJtestplace0001", "name": "Morning Brew Cafe", "address": "Indiranagar"}
    d = client.get("/api/integrations/google/places/ChIJtestplace0001/?session=s1").json()
    assert (d["city"], d["state_code"], d["pincode"]) == ("Bengaluru", "29", "560038")
    assert d["address_line1"] == "12, 80 Feet Rd" and d["address_line2"] == "Indiranagar"
    assert d["suggested_template"] == "cafe" and d["phone"] == "+918041234567" and d["latitude"] == 12.978412
    assert CostEvent.objects.filter(provider="google", tenant__isnull=True).count() == 2  # a platform cost

    client.patch("/api/me/", {"accept_terms": True}, format="json")
    made = client.post("/api/businesses/", {"name": d["name"], "template": d["suggested_template"],
                                            "google_place_id": d["place_id"],
                                            "location": {k: d[k] for k in ("city", "state_code", "pincode",
                                                                           "address_line1", "address_line2")}
                                            | {"name": "Indiranagar"}}, format="json")
    assert made.status_code == 201, made.json()
    from tenancy.models import Location

    with tenant_context(made.json()["id"]):
        loc = Location.objects.get()
        assert str(loc.latitude) == "12.978412" and loc.phone == "+918041234567"
        assert loc.google_place.rating_count == 812


def test_home_and_the_ai_see_the_rating_and_a_bad_review(shop, api, places):  # noqa: F811
    from ai import tools

    owner = api(shop["owner"], shop["tenant"])
    linked = owner.post("/api/integrations/google/link/", {"location": str(shop["location"].id),
                                                           "place_id": "ChIJtestplace0001"}, format="json")
    assert linked.status_code == 201 and linked.json()["rating"] == 4.3
    places_out = owner.get("/api/integrations/google/reviews/").json()["places"]
    assert places_out[0]["low_reviews"][0]["text"] == "Waited 25 minutes for a dosa"
    assert places_out[0]["reviews"][0]["author"] == "Vikram"  # newest first, first name only
    with tenant_context(shop["tenant"].id):
        data = tools.run("google_reviews", {}, tenant=shop["tenant"], perms=frozenset())
        assert data["places"][0]["rating_count"] == 812
    cashier = api(shop["cashier"], shop["tenant"])
    assert cashier.post("/api/integrations/google/link/", {"location": str(shop["location"].id),
                                                           "place_id": "ChIJtestplace0001"}, format="json").status_code == 403
