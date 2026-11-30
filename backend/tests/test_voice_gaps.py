"""Gaps a voice-parity run of Focus mode found: a full refund by voice, inputs the app won't take named (never dropped
quietly), leave filed for someone on the team, "mark that task done", the rota for another week, "this outlet" and a
bad outlet id, spending for a week, and the kitchen queue found by voice."""

from datetime import timedelta

import pytest
from django.utils import timezone

from ai import operations
from core.context import tenant_context

from .test_money import add as add_expense
from .test_sales import bill, line, shop  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db


def _paid_bill(client, shop):  # noqa: F811
    r = bill(client, shop, [line(shop, "Masala dosa", 2), line(shop, "Filter coffee")],
             payments=[{"method": "cash", "amount_paise": 26000}])
    assert r.status_code == 201, r.json()
    return r.json()["order"]


def _yes(client, out):
    assert out["output"].get("status") == "waiting_for_confirmation", out["output"]
    return tool(client, "confirm_action", action_id=out["output"]["action_id"])["output"]


def _refunded(shop, order_id):  # noqa: F811
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        return Order.objects.get(id=order_id).refunded_paise


# ---- 1. refunds by voice ---------------------------------------------------------------------------------------------

def test_a_full_refund_by_voice_refunds_what_is_left(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    order = _paid_bill(owner, shop)
    found = operations.describe(operations.registry()["orders_refund_create"])
    assert "full=true" in found["inputs"]["full"] and "amount_rupees" in found["inputs"]["full"]
    assert "full=true" in found["inputs"]["amount_rupees"]
    prep = tool(owner, "prepare_operation", operation_id="orders_refund_create", path_params={"id": order["id"]},
                body={"full": True, "method": "cash", "reason": "Gap fix test"}, summary="Refund the bill fully")
    done = _yes(owner, prep)
    assert done["status"] == "done", done
    assert _refunded(shop, order["id"]) == 26000
    again = tool(owner, "prepare_operation", operation_id="orders_refund_create", path_params={"id": order["id"]},
                 body={"full": True, "method": "cash", "reason": "Gap fix test"}, summary="Refund it again")
    refused = tool(owner, "confirm_action", action_id=again["output"]["action_id"])["output"]
    assert "Nothing is left to refund" in str(refused)


def test_part_and_by_line_refunds_by_voice_and_full_after_part(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    order = _paid_bill(owner, shop)
    part = tool(owner, "prepare_operation", operation_id="orders_refund_create", path_params={"id": order["id"]},
                body={"amount_rupees": 50, "method": "cash", "reason": "Gap fix test"}, summary="Refund ₹50")
    assert _yes(owner, part)["status"] == "done" and _refunded(shop, order["id"]) == 5000
    coffee = next(li for li in order["lines"] if li["name"] == "Filter coffee")
    by_line = tool(owner, "prepare_operation", operation_id="orders_refund_create", path_params={"id": order["id"]},
                   body={"lines": [{"line": coffee["id"], "qty": 1}], "method": "cash", "reason": "Gap fix test"},
                   summary="Refund the coffee")
    assert _yes(owner, by_line)["status"] == "done"
    after_line = _refunded(shop, order["id"])
    assert after_line > 5000
    full = tool(owner, "prepare_operation", operation_id="orders_refund_create", path_params={"id": order["id"]},
                body={"full": True, "method": "cash", "reason": "Gap fix test"}, summary="Refund the rest")
    assert _yes(owner, full)["status"] == "done" and _refunded(shop, order["id"]) == 26000


def test_a_missing_amount_still_never_means_everything(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    order = _paid_bill(owner, shop)
    url = f"/api/orders/{order['id']}/refund/"
    r = owner.post(url, {"method": "cash", "reason": "Gap fix test"}, format="json")
    assert r.status_code == 400 and "refund it all" in str(r.json())
    both = owner.post(url, {"full": True, "amount_paise": 100, "method": "cash", "reason": "x"}, format="json")
    assert both.status_code == 400 and "pick one" in str(both.json())
    assert _refunded(shop, order["id"]) == 0


def test_a_cashier_full_refund_still_waits_for_a_manager(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    order = _paid_bill(cashier, shop)
    r = cashier.post(f"/api/orders/{order['id']}/refund/", {"full": True, "method": "cash", "reason": "Gap fix test"},
                     format="json")
    assert r.status_code == 201 and r.json()["status"] == "requested" and r.json()["amount_paise"] == 26000
    assert _refunded(shop, order["id"]) == 0  # approval rules unchanged


# ---- 2. inputs the app won't take ------------------------------------------------------------------------------------

def test_prepare_refuses_inputs_the_app_wont_take_and_names_them(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    r = tool(owner, "prepare_operation", operation_id="customers_create", summary="Add Anita",
             body={"phone": "+919845022222", "name": "Anita", "favourite": "chai"})
    assert "favourite" in r["output"]["error"] and "Its inputs" in r["output"]["error"] and not r["actions"]
    fixed = tool(owner, "prepare_operation", operation_id="customers_create", summary="Add Anita",
                 body={"phone": "+919845022222", "name": "Anita", "id": "00000000-0000-4000-8000-000000000001"})
    assert "This can't be set here: id" in fixed["output"]["error"] and not fixed["actions"]
    # the record's id said in the body is taken as the record, not refused
    dosa = tool(owner, "read", operation_id="catalog_items_list", match="masala dosa")["output"]["rows"][0]
    ok = tool(owner, "prepare_operation", operation_id="catalog_items_partial_update", summary="Dosa to ₹125",
              body={"id": dosa["id"], "price_rupees": 125})
    assert ok["output"]["status"] == "waiting_for_confirmation", ok["output"]


# ---- 2b. leave for someone on the team -------------------------------------------------------------------------------

def _casual(client):
    return next(t for t in client.get("/api/people/leave-types/balances/").json() if t["name"] == "Casual leave")


def _member_id(shop, user):  # noqa: F811
    with tenant_context(shop["tenant"].id):
        from tenancy.models import Membership

        return str(Membership.objects.get(user=user).id)


def test_a_manager_files_leave_for_staff_by_voice_and_staff_only_for_themselves(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    meena = _member_id(shop, shop["cashier"])
    day = (timezone.localdate() + timedelta(days=3)).isoformat()
    prep = tool(owner, "prepare_operation", operation_id="people_leave_create", summary="Casual leave for the cashier",
                body={"membership": meena, "leave_type": _casual(owner)["leave_type"], "start_date": day,
                      "end_date": day})
    done = _yes(owner, prep)
    assert done["status"] == "done", done
    with tenant_context(shop["tenant"].id):
        from people.models import LeaveRequest

        req = LeaveRequest.objects.get(start_date=day)
        assert str(req.membership_id) == meena  # for her, not for the owner who said it
    # the owner can cancel what they filed
    assert owner.post(f"/api/people/leave/{req.id}/cancel/").json()["status"] == "cancelled"
    # a team member files only for themselves
    manager = _member_id(shop, shop["manager"])
    r = cashier.post("/api/people/leave/", {"membership": manager, "leave_type": _casual(cashier)["leave_type"],
                                            "start_date": day, "end_date": day}, format="json")
    assert r.status_code == 403
    own = cashier.post("/api/people/leave/", {"leave_type": _casual(cashier)["leave_type"], "start_date": day,
                                              "end_date": day}, format="json")
    assert own.status_code == 201 and own.json()["membership"] == meena


# ---- 3. "mark that task done" ----------------------------------------------------------------------------------------

def test_mark_a_task_done_by_voice_in_one_go(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    task = owner.post("/api/tasks/", {"title": "Call the gas agency", "location": str(shop["location"].id)},
                      format="json").json()
    hint = operations.describe(operations.registry()["tasks_progress_create"])["inputs"]
    assert "catalog_items_list" not in hint["items"] and "tasks_list" in hint["items"]
    prep = tool(owner, "prepare_operation", operation_id="tasks_progress_create", path_params={"id": task["id"]},
                body={"all_done": True}, summary="Mark the gas agency task done")
    assert _yes(owner, prep)["status"] == "done"
    with tenant_context(shop["tenant"].id):
        from tasks.models import Task

        assert Task.objects.get(id=task["id"]).status == "done"


def test_all_done_says_which_items_need_a_proof_photo(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    closing = next(t for t in cashier.get("/api/tasks/").json() if t["title"] == "Closing")
    r = cashier.post(f"/api/tasks/{closing['id']}/progress/", {"all_done": True}, format="json")
    assert r.status_code == 400 and "proof photo" in r.json()["detail"]
    photo_item = next(i for i in closing["items"] if i["photo_required"])
    assert photo_item["text"] in r.json()["missing"]
    after = next(t for t in cashier.get("/api/tasks/").json() if t["title"] == "Closing")
    assert not any(i["done"] for i in after["items"])  # nothing ticked by a refused "all done"


# ---- 4. the rota for another week -----------------------------------------------------------------------------------

def test_the_rota_for_another_week_by_date_or_day_and_by_person(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    meena = _member_id(shop, shop["cashier"])
    later = timezone.localdate() + timedelta(days=15)
    made = owner.post("/api/people/shifts/", {"membership": meena, "location": str(shop["location"].id),
                                              "day": later.isoformat(), "start": "09:00", "end": "17:00"},
                      format="json")
    assert made.status_code == 201, made.json()
    q = operations.describe(operations.registry()["people_shifts_list"])["query"]
    assert "week" in q["date"] and "membership" in q
    this_week = tool(owner, "read", operation_id="people_shifts_list")["output"]
    assert this_week["found"] == 0
    for query in ({"date": later.isoformat()}, {"day": later.isoformat()},
                  {"date": later.isoformat(), "membership": meena}):
        out = tool(owner, "read", operation_id="people_shifts_list", query=query)["output"]
        assert out["found"] == 1, (query, out)
    other = _member_id(shop, shop["manager"])
    assert tool(owner, "read", operation_id="people_shifts_list",
                query={"date": later.isoformat(), "membership": other})["output"]["found"] == 0
    wrong = tool(owner, "read", operation_id="people_shifts_list", query={"week_of": later.isoformat()})["output"]
    assert "doesn't take week_of" in wrong["error"] and "date" in wrong["error"]


# ---- 5. "this outlet" and a bad outlet id -----------------------------------------------------------------------------

def test_a_bad_outlet_is_a_400_and_this_is_the_callers_outlet(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    owner.post("/api/orders/amount/", {"location": str(shop["location"].id), "amount_paise": 50000,
                                       "description": "Catering"}, format="json")
    for url in ("/api/orders/open/", "/api/orders/", "/api/kitchen/tickets/", "/api/money/expenses/",
                "/api/resources/", "/api/tasks/", "/api/sales/transactions/"):
        bad = owner.get(url, {"location": "nowhere"})
        assert bad.status_code == 400 and "isn't an outlet" in str(bad.json()), (url, bad.status_code)
    this = owner.get("/api/orders/open/", {"location": "this"})
    assert this.status_code == 200 and len(this.json()) == 1
    out = tool(owner, "read", operation_id="orders_open_list", query={"location": "this"})["output"]
    assert out["found"] == 1 and "error" not in out

    with tenant_context(shop["tenant"].id):
        from tenancy.models import Location

        Location.objects.create(name="Second", code="SEC", city="Bengaluru", state_code="29")
    assert owner.get("/api/orders/open/", {"location": "this"}).status_code == 400  # which one isn't known
    every = tool(owner, "read", operation_id="orders_open_list", query={"location": "this"})["output"]
    assert every["found"] == 1 and "every outlet" in every["note"]
    here = tool(owner, "read", operation_id="orders_open_list", query={"location": "current"},
                _focus_outlet=str(shop["location"].id))["output"]
    assert here["found"] == 1 and "note" not in here


# ---- 6. spending for a week -----------------------------------------------------------------------------------------

def test_expenses_for_this_week_today_or_a_range(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    today = timezone.localdate()
    assert add_expense(owner, shop, vendor="BESCOM", amount_paise=118000).status_code == 201
    long_ago = today - timedelta(days=40)
    assert add_expense(owner, shop, vendor="Old rent", amount_paise=500000,
                       spent_on=long_ago.isoformat()).status_code == 201
    week = tool(owner, "expenses_overview", period="this_week")["output"]
    assert week["period"] == "this_week" and week["total_rupees"] == 1180 and week["expenses"] == 1
    assert week["latest"][0]["vendor"] == "BESCOM" and "regular_bills_due" in week
    assert tool(owner, "expenses_overview", period="today")["output"]["total_rupees"] == 1180
    span = tool(owner, "expenses_overview", start=long_ago.isoformat(), end=today.isoformat())["output"]
    assert span["total_rupees"] == 6180
    month = tool(owner, "expenses_overview")["output"]  # a month, as before
    assert "month" in month and "year" in month


# ---- 7. the kitchen queue -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said", ["what's pending in the kitchen", "kitchen queue", "what is still preparing in the kitchen",
                                  "pending KOT"])
def test_the_kitchen_queue_is_found_by_voice(said):
    assert operations.search(said, None, 3)[0][1].id == "kitchen_tickets_list"
