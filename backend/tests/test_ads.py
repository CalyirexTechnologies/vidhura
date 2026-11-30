"""Ads: our own promotions and partner brands on the customer screen and bills; approval; views and earnings."""

import pytest

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_partner_ads_need_a_yes_then_show_on_bills_and_the_customer_screen(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    own = owner.post("/api/ads/items/", {"title": "Earn points on every bill", "body": "Ask us to join loyalty.",
                                         "slots": ["receipt", "customer_screen"]}, format="json")
    assert own.status_code == 201 and own.json()["status"] == "live"
    gym = owner.post("/api/ads/items/", {"kind": "partner", "advertiser": "FitHub Gym", "title": "First week free",
                                         "code": "MIST7", "slots": ["receipt"], "category": "fitness", "status": "pending",
                                         "pay": "per_1000_views", "rate_paise": 20000}, format="json").json()
    assert owner.post("/api/ads/items/", {"title": "x", "slots": ["billboard"]}, format="json").status_code == 400
    assert cashier.post("/api/ads/items/", {"title": "x", "slots": ["receipt"]}, format="json").status_code == 403
    owner.post(f"/api/ads/items/{gym['id']}/decide/", {"approve": True}, format="json")

    seen = set()
    for _ in range(4):
        r = bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}]).json()
        seen.add(r["receipt"]["ad"]["title"])
    assert seen == {"Earn points on every bill", "First week free"}  # bills take turns
    overview = owner.get("/api/ads/").json()
    assert overview["views_by_slot"]["receipt"] == 4 and overview["live"] == 2
    row = next(a for a in overview["ads"] if a["title"] == "First week free")
    assert row["views_month"] == 2 and row["earned_month_paise"] == 2 * 20000 // 1000

    loc = str(shop["location"].id)
    cashier.post("/api/display/", {"location": loc, "bill": {"lines": [{"name": "Filter coffee", "qty": 1,
                                                                        "total_paise": 4000}], "total_paise": 4000}},
                 format="json")
    screen = cashier.get(f"/api/display/?location={loc}").json()
    assert screen["bill"]["total_paise"] == 4000 and screen["ad"]["title"] == "Earn points on every bill"
    owner.put("/api/ads/", {"enabled": True, "partners": False, "blocked": []}, format="json")
    assert all(bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}])
               .json()["receipt"]["ad"]["title"] == "Earn points on every bill" for _ in range(2))
