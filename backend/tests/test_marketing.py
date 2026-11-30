"""Marketing studio: audiences, AI drafts, WhatsApp campaigns with results, influencers whose fee lands in Expenses."""

from datetime import date

import pytest

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_campaign_reaches_only_people_who_said_yes_and_counts_what_it_brought(shop, api, model):  # noqa: F811
    script, calls = model
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678", customer_name="Ravi", opt_in=True,
         payments=[{"method": "upi", "amount_paise": 11000}])
    bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45679", customer_name="Sita", opt_in=False,
         payments=[{"method": "upi", "amount_paise": 11000}])
    groups = {a["key"]: a["count"] for a in owner.get("/api/marketing/audiences/").json()["audiences"]}
    assert groups["all"] == 1 and groups["new"] == 1  # Sita said no, so she is never in an audience

    offer = owner.post("/api/marketing/offers/", {"code": "come back 10", "name": "Come back", "kind": "percent",
                                                  "value": 10}, format="json").json()
    assert offer["code"] == "COMEBACK10"
    script.append(reply([Block(type="tool_use", id="t1", name="drafts", input={"options": [
        {"text": "Hi {name}, your dosa misses you. 10% off with COMEBACK10 this week. – Chai Point"}]})], "tool_use"))
    drafts = owner.post("/api/marketing/write/", {"goal": "bring people back", "channel": "whatsapp",
                                                  "offer": offer["id"]}, format="json").json()["drafts"]
    assert "{name}" in drafts[0]["text"] and "COMEBACK10" in calls[0]["messages"][0]["content"]

    campaign = owner.post("/api/marketing/campaigns/", {"name": "Come back", "message": drafts[0]["text"],
                                                        "audience": "all", "offer": offer["id"]}, format="json").json()
    assert campaign["audience_size"] == 1 and campaign["status"] == "draft"
    sent = owner.post(f"/api/marketing/campaigns/{campaign['id']}/send/").json()
    assert sent["status"] == "sent" and sent["sent_count"] == 1
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], offer_code="COMEBACK10", customer_phone="98123 45678",
         payments=[{"method": "upi", "amount_paise": 19800}])
    results = owner.get(f"/api/marketing/campaigns/{campaign['id']}/").json()["results"]
    assert results["visits"] == 1 and results["revenue_paise"] == 19800
    assert cashier.get("/api/marketing/campaigns/").status_code == 403


def test_an_influencer_fee_lands_in_expenses_and_their_code_counts_sales(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    code = owner.post("/api/marketing/offers/", {"code": "FOODIEBLR", "name": "Foodie", "kind": "percent", "value": 15},
                      format="json").json()
    collab = owner.post("/api/marketing/influencers/", {"name": "Bengaluru Foodie", "handle": "@blrfoodie",
                                                        "fee_paise": 500000, "offer": code["id"], "status": "posted",
                                                        "posted_on": str(date.today())}, format="json").json()
    bill(cashier, shop, [line(shop, "Masala dosa", 10)], offer_code="FOODIEBLR",
         payments=[{"method": "upi", "amount_paise": 93500}])
    row = owner.get("/api/marketing/influencers/").json()[0]
    assert row["results"]["visits"] == 1 and row["results"]["revenue_paise"] == 93500
    with tenant_context(shop["tenant"].id):
        from ai import tools
        from money.models import Expense

        spend = Expense.objects.get(source="influencer", source_ref=collab["id"])
        assert spend.amount_paise == 500000 and spend.category.main == "marketing"
        assert tools.run("marketing_overview", {}, tenant=shop["tenant"])["influencers"][0]["revenue_rupees"] == 935
    owner.patch(f"/api/marketing/influencers/{collab['id']}/", {"status": "done"}, format="json")
    with tenant_context(shop["tenant"].id):
        assert Expense.objects.filter(source="influencer").count() == 1  # never twice


def test_a_creators_reach_comes_from_a_screenshot_or_youtube_and_gives_cost_per_view(shop, api, model, monkeypatch, settings):  # noqa: F811,E501
    import json
    import urllib.request

    from django.core.files.uploadedfile import SimpleUploadedFile

    script, calls = model
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    code = owner.post("/api/marketing/offers/", {"code": "REELS", "name": "Reels", "kind": "percent", "value": 10},
                      format="json").json()
    collab = owner.post("/api/marketing/influencers/", {"name": "Reel Rani", "handle": "@reelrani", "platform": "instagram",
                                                        "fee_paise": 300000, "offer": code["id"], "status": "posted",
                                                        "posted_on": str(date.today())}, format="json").json()
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], offer_code="REELS", payments=[{"method": "upi", "amount_paise": 19800}])
    script.append(reply([Block(type="tool_use", id="t1", name="post_insights", input={
        "platform": "instagram", "views": 24000, "reach": 18000, "likes": 1500, "comments": 120, "shares": 300,
        "saves": 480})], "tool_use"))
    shot = SimpleUploadedFile("insights.png", b"PNGfake", content_type="image/png")
    row = owner.post(f"/api/marketing/influencers/{collab['id']}/read-insights/", {"image": shot},
                     format="multipart").json()
    assert row["views"] == 24000 and row["saves"] == 480 and row["metrics_source"] == "screenshot"
    r = row["results"]
    assert r["cost_per_1000_views_paise"] == 12500 and r["engagement_pct"] == 10.0  # ₹3,000 / 24k views; 2,400 / 24k
    assert r["cost_per_visit_paise"] == 300000 and r["visits_per_1000_views"] == 0.04
    assert calls[0]["messages"][0]["content"][0]["type"] == "image"
    typed = owner.patch(f"/api/marketing/influencers/{collab['id']}/", {"views": 30000}, format="json").json()
    assert typed["metrics_source"] == "typed" and typed["results"]["cost_per_1000_views_paise"] == 10000
    assert cashier.post(f"/api/marketing/influencers/{collab['id']}/fetch-stats/").status_code == 403

    settings.GOOGLE = {**settings.GOOGLE, "PLACES_API_KEY": "test-key"}
    yt = owner.post("/api/marketing/influencers/", {"name": "Dosa Diaries", "handle": "@dosadiaries", "platform": "youtube",
                                                    "fee_paise": 500000, "status": "posted",
                                                    "post_url": "https://youtube.com/shorts/abcDEF12345"},
                    format="json").json()

    class Answer:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen = []

    def fake_open(url, timeout=0):
        seen.append(url)
        return Answer(json.dumps({"items": [{"statistics": {"viewCount": "52000", "likeCount": "3100",
                                                              "commentCount": "210"}}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    got = owner.post(f"/api/marketing/influencers/{yt['id']}/fetch-stats/").json()
    assert got["views"] == 52000 and got["metrics_source"] == "youtube" and "id=abcDEF12345" in seen[0]
    with tenant_context(shop["tenant"].id):
        from ai import tools
        from metering.models import CostEvent

        creators = {i["handle"]: i for i in tools.run("marketing_overview", {}, tenant=shop["tenant"])["influencers"]}
        assert creators["@dosadiaries"]["views"] == 52000 and creators["@reelrani"]["platform"] == "instagram"
        assert CostEvent.objects.filter(feature="google.youtube").count() == 1


def test_campaign_results_count_only_people_who_got_the_message(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678", customer_name="Ravi", opt_in=True,
         payments=[{"method": "upi", "amount_paise": 11000}])
    offer = owner.post("/api/marketing/offers/", {"code": "NEW15", "name": "New", "kind": "percent", "value": 15},
                       format="json").json()
    campaign = owner.post("/api/marketing/campaigns/", {"name": "New customers", "message": "Hi {name}, NEW15",
                                                        "audience": "all", "offer": offer["id"]}, format="json").json()
    owner.post(f"/api/marketing/campaigns/{campaign['id']}/send/")
    for phone in ("98123 40001", "98123 40002", "98123 40003"):  # friends who were sent the code by someone else
        r = bill(cashier, shop, [line(shop, "Masala dosa")], offer_code="NEW15", customer_phone=phone,
                 payments=[{"method": "upi", "amount_paise": 9400}])
        assert r.status_code == 201, r.json()
    r = owner.get(f"/api/marketing/campaigns/{campaign['id']}/").json()["results"]
    assert r["came_back"] == 0 and r["came_back_pct"] == 0 and r["others_used_code"] == 3
    assert r["return_x"] is None and r["still_counting"] is True  # a few paise spent: no silly multiplier
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], offer_code="NEW15", customer_phone="98123 45678",
         payments=[{"method": "upi", "amount_paise": 18700}])
    r = owner.get(f"/api/marketing/campaigns/{campaign['id']}/").json()["results"]
    assert r["came_back"] == 1 and r["came_back_pct"] == 100.0 and r["used_code"] == 1
    assert r["revenue_paise"] == 18700 and r["discount_paise"] == 3300 and r["total_cost_paise"] == r["cost_paise"] + 3300
