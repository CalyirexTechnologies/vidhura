"""AI-first home: the 'needs you now' feed, the dashboard, targets, and AI actions that wait for a confirm."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401 - the scripted model fixture
from .test_sales import bill, line, shop  # noqa: F401 - the shop fixture

pytestmark = pytest.mark.django_db


def test_feed_shows_what_needs_the_owner_and_hides_it_from_others(shop, api):  # noqa: F811
    from catalog.models import Item
    from sales.models import CashShift

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        CashShift.objects.create(location=shop["location"], status="closed", expected_paise=500000,
                                 counted_paise=480000, closed_at=timezone.now() - timedelta(hours=3))
        Item.objects.filter(name="Veg puff").update(cost_paise=None)
    kinds = {i["kind"]: i for i in owner.get("/api/home/feed/").json()}
    assert kinds["cash_short"]["severity"] == "high" and "₹200" in kinds["cash_short"]["title"]
    assert "cost_missing" in kinds
    assert list(kinds)[0] == "cash_short"  # most urgent first
    cashier_kinds = {i["kind"] for i in cashier.get("/api/home/feed/").json()}
    assert "cost_missing" not in cashier_kinds  # cashiers can't see costs


def test_dashboard_has_expected_by_close_target_and_open_orders(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}])
    bill(cashier, shop, [line(shop, "Filter coffee")], hold=True)
    assert owner.put("/api/home/targets/", {"amount_paise": 2_000_000}, format="json").status_code == 200
    assert cashier.put("/api/home/targets/", {"amount_paise": 1}, format="json").status_code == 403
    d = owner.get("/api/home/dashboard/").json()
    assert d["today"]["sales_paise"] == 11000 and d["target_paise"] == 2_000_000
    assert d["target_progress_pct"] == 0.6
    assert len(d["open_orders"]) == 1 and d["top_categories"][0]["name"] == "Food"
    assert d["expected_by_close_paise"] is None  # no history yet, so no guess
    assert any(s["key"] == "first_bill" and s["done"] for s in d["getting_started"])


def test_ai_offers_an_action_and_it_happens_only_on_confirm(shop, api, model):  # noqa: F811
    from catalog.models import Item

    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    script += [reply([Block(type="tool_use", id="t1", name="mark_sold_out",
                            input={"item": "masala dosa", "sold_out": True})], "tool_use"),
               reply([Block(type="text", text="Ready: tap Confirm to mark Masala dosa sold out.")], "end_turn")]
    r = owner.post("/api/ai/ask/", {"message": "dosa is finished for today"}, format="json").json()
    assert r["actions"][0]["summary"] == "Mark Masala dosa sold out for today" and r["actions"][0]["status"] == "pending"
    with tenant_context(shop["tenant"].id):
        assert Item.objects.get(name="Masala dosa").sold_out_on is None  # nothing happened yet
    done = owner.post(f"/api/ai/actions/{r['actions'][0]['id']}/confirm/").json()
    assert done["status"] == "done"
    with tenant_context(shop["tenant"].id):
        assert Item.objects.get(name="Masala dosa").sold_out_on == timezone.localdate()
    assert owner.post(f"/api/ai/actions/{r['actions'][0]['id']}/confirm/").status_code == 400  # only once


def test_confirming_checks_the_confirming_persons_permission(shop, api, model):  # noqa: F811
    from ai.models import PendingAction

    with tenant_context(shop["tenant"].id):
        from tenancy.models import Membership

        owner_m = Membership.objects.get(user=shop["owner"])
        action = PendingAction.objects.create(kind="add_task", summary="Add task: Deep clean", requested_by=owner_m,
                                              params={"title": "Deep clean", "due_time": ""})
    manager = api(shop["manager"], shop["tenant"])
    assert manager.post(f"/api/ai/actions/{action.id}/confirm/").json()["status"] == "done"
    with tenant_context(shop["tenant"].id):
        from tasks.models import Task

        assert Task.objects.filter(title="Deep clean", kind="one_off").exists()
