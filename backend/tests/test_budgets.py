"""Monthly budgets connected to spending: expenses and campaigns count against them, a campaign shows what it costs
and what would be left, sending past the marketing budget waits for the owner, and the AI and reports can see them."""

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_money import category
from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def set_budget(shop, main, paise):  # noqa: F811
    from money.models import Budget

    with tenant_context(shop["tenant"].id):
        Budget.objects.update_or_create(main=main, location=None, defaults={"amount_paise": paise})


def spend(client, shop, paise, main="marketing"):  # noqa: F811
    return client.post("/api/money/expenses/", {
        "location": str(shop["location"].id), "category": category(shop, main), "spent_on": timezone.localdate().isoformat(),
        "amount_paise": paise, "gst_paise": 0, "vendor": "Print shop", "note": "Flyers"}, format="json")


def test_budget_status_counts_spending_and_a_planned_campaign(shop, api):  # noqa: F811
    from money.services import budget_status

    owner = api(shop["owner"], shop["tenant"])
    set_budget(shop, "marketing", 100_000)
    assert spend(owner, shop, 60_000).status_code == 201
    with tenant_context(shop["tenant"].id):
        s = budget_status("marketing")
        assert (s["budget_paise"], s["spent_paise"], s["left_paise"], s["over"]) == (100_000, 60_000, 40_000, False)
        planned = budget_status("marketing", planned_paise=50_000)
        assert planned["over_after"] and planned["left_after_paise"] == -10_000
        assert "would go ₹100 over" in planned["line"]
        assert budget_status("rent")["budget_paise"] is None  # no budget set: says so, never blocks


def test_an_expense_that_takes_its_group_over_budget_says_so(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    set_budget(shop, "marketing", 50_000)
    first = spend(owner, shop, 40_000).json()
    assert first["budget_warning"] == ""
    second = spend(owner, shop, 20_000).json()
    assert "Marketing is over budget this month" in second["budget_warning"]


def test_a_campaign_shows_its_budget_and_sending_past_it_waits_for_the_owner(shop, api):  # noqa: F811
    from audit.models import AuditLog

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678", customer_name="Ravi", opt_in=True,
         payments=[{"method": "upi", "amount_paise": 11000}])
    set_budget(shop, "marketing", 100)
    spend(owner, shop, 500)  # already over this month's marketing budget
    campaign = owner.post("/api/marketing/campaigns/", {"name": "Come back", "message": "Hi {name}, 10% off",
                                                        "audience": "all"}, format="json").json()
    assert campaign["status"] == "draft"  # saving a draft is never blocked
    b = campaign["budget"]
    assert b["over_after"] and b["budget_paise"] == 100 and "Marketing budget this month" in b["line"]

    refused = owner.post(f"/api/marketing/campaigns/{campaign['id']}/send/", {}, format="json")
    assert refused.status_code == 409 and refused.json()["code"] == "over_budget"
    assert refused.json()["can_override"] is True
    assert owner.get(f"/api/marketing/campaigns/{campaign['id']}/").json()["status"] == "draft"

    manager = api(shop["manager"], shop["tenant"])
    r = manager.post(f"/api/marketing/campaigns/{campaign['id']}/send/", {"over_budget_ok": True}, format="json")
    assert r.status_code in (403, 409)  # a manager can't send past the budget (or can't send at all)
    if r.status_code == 409:
        assert r.json()["can_override"] is False

    sent = owner.post(f"/api/marketing/campaigns/{campaign['id']}/send/", {"over_budget_ok": True}, format="json")
    assert sent.status_code == 200 and sent.json()["status"] == "sent" and sent.json()["budget"] is None
    with tenant_context(shop["tenant"].id):
        assert AuditLog.objects.filter(action="marketing.over_budget_send").exists()


def test_within_budget_a_campaign_sends_as_before(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678", customer_name="Ravi", opt_in=True,
         payments=[{"method": "upi", "amount_paise": 11000}])
    set_budget(shop, "marketing", 1_000_000)
    campaign = owner.post("/api/marketing/campaigns/", {"name": "Hello", "message": "Hi {name}", "audience": "all"},
                          format="json").json()
    assert campaign["budget"]["over_after"] is False
    assert owner.post(f"/api/marketing/campaigns/{campaign['id']}/send/").json()["status"] == "sent"


def test_the_ai_and_the_daily_report_see_the_budgets(shop, api):  # noqa: F811
    from ai import tools
    from home import eod

    owner = api(shop["owner"], shop["tenant"])
    set_budget(shop, "marketing", 10_000)
    spend(owner, shop, 25_000)
    with tenant_context(shop["tenant"].id):
        data = tools.run("expenses_overview", {}, tenant=shop["tenant"], perms=frozenset({"money.expenses.view"}))
        mk = next(b for b in data["budgets"] if b["main"] == "marketing")
        assert mk["over"] and mk["spent_rupees"] == 250 and "budget this month" in mk["line"]
        r = eod.build()
        seen = eod.observations(r, r.get("money") or {"drawers": []})["seen"]
        assert any("Marketing is over budget this month" in s for s in seen)
