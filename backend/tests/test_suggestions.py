"""What Vidhura brings up unasked in Focus mode: one thing at a time, at most every ten minutes, never mid-job, never
again the same day once dismissed, quieter after two "not now"s, and remembered across reconnects."""

from datetime import timedelta

import pytest
from django.utils import timezone

from ai import suggestions
from ai.models import AssistantPreference, SuggestionMemory
from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db


def _held_bill(client, shop, hours=5):  # noqa: F811
    order = bill(client, shop, [line(shop, "Masala dosa")], hold=True).json()["order"]
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        Order.objects.filter(id=order["id"]).update(created_at=timezone.now() - timedelta(hours=hours))
    return order


def _licence(shop, days):  # noqa: F811
    with tenant_context(shop["tenant"].id):
        from compliance.models import Licence

        return Licence.objects.create(name="Trade licence", expires_on=timezone.localdate() + timedelta(days=days))


def _next(client, reason="after_task", **extra):
    return tool(client, "suggestions_next", reason=reason, **extra)["output"]


def _free_cap(shop, heard=True):  # noqa: F811
    """Ten minutes later (and, with heard, half an hour after anything was said and left unanswered)."""
    with tenant_context(shop["tenant"].id):
        AssistantPreference.objects.update(last_offered_at=timezone.now() - timedelta(minutes=11))
        if heard:
            SuggestionMemory.objects.filter(state="shown").update(shown_at=timezone.now() - timedelta(minutes=31))


def test_one_suggestion_per_call_at_most_every_ten_minutes_with_stable_keys(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    _licence(shop, 3)
    first = _next(owner)
    s = first["suggestion"]
    assert set(s) >= {"key", "urgency", "say"} and "By the way" in first["how"]
    assert s["key"].startswith("licence:")  # both are for today; the licence source comes first
    assert "items" not in first  # only one comes back per call
    assert _next(owner)["why"] == "too_soon"  # the cap
    _free_cap(shop, heard=False)
    second = _next(owner)["suggestion"]
    assert second["key"] != s["key"]  # said a moment ago and not answered: not said again yet
    with tenant_context(shop["tenant"].id):
        from tenancy.models import Membership

        me = Membership.objects.get(user=shop["owner"])
        perms = {"sales.orders.view", "business.settings.view"}
        keys1 = [i["key"] for i in suggestions.collect(me, perms)]
        keys2 = [i["key"] for i in suggestions.collect(me, perms)]
    assert keys1 == keys2 and len(keys1) == 2  # the same keys every time


def test_dismissed_and_not_today_never_come_back_the_same_day_even_after_a_reconnect(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    s = _next(owner)["suggestion"]
    said = tool(owner, "suggestion_response", key=s["key"], response="dismissed")["output"]
    assert said["ok"] and said["state"] == "dismissed"
    _free_cap(shop)
    assert _next(owner)["suggestion"] is None
    again = api(shop["owner"], shop["tenant"])  # a new session
    _free_cap(shop)
    assert _next(again)["suggestion"] is None
    # Tomorrow it may come back.
    with tenant_context(shop["tenant"].id):
        SuggestionMemory.objects.update(hidden_on=timezone.localdate() - timedelta(days=1))
    _free_cap(shop)
    assert _next(again)["suggestion"]["key"] == s["key"]
    tool(again, "suggestion_response", key=s["key"], response="not_today")
    _free_cap(shop)
    assert _next(again)["suggestion"] is None


def test_later_waits_and_two_noes_make_it_urgent_only(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    _licence(shop, 4)  # today
    lic = _next(owner)["suggestion"]
    reply = tool(owner, "suggestion_response", key=lic["key"], response="later")["output"]
    assert "come back to that later" in reply["note"]
    _free_cap(shop)
    held = _next(owner)["suggestion"]
    assert held["key"].startswith("held_bills:")
    tool(owner, "suggestion_response", key=held["key"], response="later")
    _free_cap(shop)
    # Two "not now"s in this session: only urgent things now. An urgent one still gets through.
    assert _next(owner)["suggestion"] is None
    urgent = _licence(shop, -2)
    _free_cap(shop)
    got = _next(owner)["suggestion"]
    assert got["urgency"] == "urgent" and str(urgent.id) in got["key"]
    # "Later" runs out.
    with tenant_context(shop["tenant"].id):
        SuggestionMemory.objects.update(snoozed_until=timezone.now() - timedelta(minutes=1),
                                        answered_at=timezone.now() - timedelta(hours=2))
    tool(owner, "suggestion_response", key=got["key"], response="done")
    _free_cap(shop)
    assert _next(owner)["suggestion"]["key"] in (lic["key"], held["key"])


def test_urgent_only_and_pause_preferences(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    out = tool(owner, "suggestion_preferences", mode="urgent_only")["output"]
    assert out["mode"] == "urgent_only" and out["until"]
    assert _next(owner)["suggestion"] is None  # held bills aren't urgent
    assert _next(owner, "open_question")["suggestion"] is None
    tool(owner, "suggestion_preferences", mode="pause", minutes=30)
    _licence(shop, -1)
    assert _next(owner)["why"] == "paused"
    # Asked directly, they still get what is pending.
    listed = _next(owner, "user_asked")
    assert listed["count"] == 2 and {i["urgency"] for i in listed["items"]} == {"urgent", "today"}
    assert listed["items"][0]["urgency"] == "urgent"
    tool(owner, "suggestion_preferences", mode="normal")
    _free_cap(shop)
    assert _next(owner)["suggestion"] is not None


def test_nothing_is_brought_up_mid_job(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    assert _next(owner, busy=True)["why"] == "busy"  # the screen says a yes or a QR is waiting
    assert _next(owner, _focus_busy=True)["why"] == "busy"
    made = tool(owner, "create_bill", items=[{"name": "Filter coffee"}])  # a "Shall I?" waiting
    assert made["output"]["status"] == "waiting_for_confirmation"
    assert _next(owner)["why"] == "busy"
    assert _next(owner, "open_question")["why"] == "busy"
    dropped = tool(owner, "cancel_action", action_id=made["actions"][0]["id"])["output"]
    assert dropped["by_the_way"]["key"].startswith("held_bills:")  # the job ended: now it may come up


def test_completed_items_disappear(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    order = _held_bill(owner, shop)
    assert _next(owner, "user_asked")["count"] == 1
    paid = owner.post(f"/api/orders/{order['id']}/pay/", {"method": "cash"}, format="json")
    assert paid.status_code in (200, 201), paid.content
    assert _next(owner, "user_asked")["count"] == 0


def test_each_business_and_person_has_its_own(shop, api, make_user, make_business):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    other_owner = make_user("Other")
    other_tenant = make_business(other_owner, "cafe", "Other Cafe")
    other = api(other_owner, other_tenant)
    assert _next(other, "user_asked")["count"] == 0  # the first café's bill isn't theirs
    s = _next(owner)["suggestion"]
    tool(owner, "suggestion_response", key=s["key"], response="dismissed")
    with tenant_context(other_tenant.id):
        assert not SuggestionMemory.objects.filter(key=s["key"]).exists()
    # The manager of the first café still hears about it: dismissals are per person.
    manager = api(shop["manager"], shop["tenant"])
    assert any(i["key"] == s["key"] for i in _next(manager, "user_asked")["items"])


def test_a_finished_job_carries_one_suggestion_and_a_bill_still_going_carries_none(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    made = tool(owner, "create_bill", items=[{"name": "Filter coffee"}])
    saved = tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    assert saved["output"]["status"] == "done" and "by_the_way" not in saved["output"]  # payment comes next
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        Order.objects.filter(status="open").update(updated_at=timezone.now() - timedelta(hours=1))
    again = tool(owner, "create_bill", items=[{"name": "Masala dosa"}])
    dropped = tool(owner, "cancel_action", action_id=again["actions"][0]["id"])["output"]
    assert dropped["status"] == "cancelled"
    assert dropped["by_the_way"]["key"].startswith("held_bills:") and "By the way" in dropped["by_the_way"]["how"]
    # ...and it counts against the cap like any other.
    assert _next(owner)["why"] == "too_soon"


def test_a_change_to_an_open_bill_turned_down_carries_no_suggestion(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _held_bill(owner, shop)
    made = tool(owner, "prepare_operation", operation_id="orders_amount_create", summary="Bill ABC ₹500",
                body={"amount_rupees": 500, "buyer_name": "ABC Company"})
    tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    change = tool(owner, "prepare_operation", operation_id="orders_partial_update", body={"amount_rupees": 600},
                  summary="Make it ₹600")
    dropped = tool(owner, "cancel_action", action_id=change["actions"][0]["id"])["output"]
    assert dropped["status"] == "cancelled" and "by_the_way" not in dropped  # that bill is still being worked on
