"""'Rate your visit': the link on the bill, a happy customer sent to Google, an unhappy one sent to the owner."""

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_the_bill_link_routes_happy_customers_to_google_and_unhappy_ones_to_the_owner(shop, api):  # noqa: F811
    from home.services import feed
    from integrations.models import GooglePlace

    cashier, owner, public = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"]), api()
    with tenant_context(shop["tenant"].id):
        GooglePlace.objects.create(location=shop["location"], place_id="ChIJrealplace1234", name="Chai Point")
    happy = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678", customer_name="Ravi Kumar",
                 payments=[{"method": "upi", "amount_paise": 11000}]).json()
    path = happy["receipt"]["feedback_path"]
    assert path.startswith("/r/")
    token = path[3:]
    page = public.get(f"/api/public/feedback/{token}/").json()  # no sign-in: the link is the key
    assert page["business"] == "Chai Point" and page["first_name"] == "Ravi" and page["submitted"] is False
    r = public.post(f"/api/public/feedback/{token}/", {"rating": 5, "comment": "Lovely dosa"}, format="json").json()
    assert r["google_url"] == "https://search.google.com/local/writereview?placeid=ChIJrealplace1234"
    public.post(f"/api/public/feedback/{token}/google/")

    sad = bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}]).json()
    sad_token = sad["receipt"]["feedback_path"][3:]
    r = public.post(f"/api/public/feedback/{sad_token}/", {"rating": 2, "comment": "Cold and late"}, format="json").json()
    assert r["google_url"] == ""  # unhappy customers aren't pushed to Google: the owner hears it first
    with tenant_context(shop["tenant"].id):
        item = next(i for i in feed({"customers.records.view"}) if i["kind"] == "feedback")
        assert item["severity"] == "high" and "Cold and late" in item["title"]
    s = owner.get("/api/feedback/summary/").json()
    assert s["responses"] == 2 and s["sent_to_google"] == 1 and s["to_fix"][0]["comment"] == "Cold and late"
    assert public.get("/api/public/feedback/forged-token/").status_code == 400


def test_the_ai_can_read_feedback_with_star_counts(shop, api):  # noqa: F811
    from ai import tools

    with tenant_context(shop["tenant"].id):
        data = tools.run("customer_feedback", {}, tenant=shop["tenant"])  # star counts are keyed by number
        assert data["by_stars"] == {1: 0, 2: 0, 3: 0, 4: 0, 5: 0} and data["responses"] == 0
