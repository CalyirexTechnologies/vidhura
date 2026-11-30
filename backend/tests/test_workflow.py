"""Guided jobs in Focus mode: the manager asks only for what is missing (one question at a time), carries on from the
right step after a change, a pause or a reconnect, and never skips a yes; the job under way keeps reminders quiet."""

import pytest

from ai import workflow
from core.context import tenant_context

from .test_sales import shop  # noqa: F401
from .test_upi import cashfree  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db


def nxt(out):
    return out["output"]["next"]


def run_do(client, step):
    """Run what the manager said to run (one tool or several in order), as the voice model would."""
    todo = step["do"] if isinstance(step["do"], list) else [step["do"]]
    return [tool(client, d["tool"], **d["args"]) for d in todo]


def test_every_kind_of_job_is_declared_with_steps_ending_in_done():
    for kind, flow in workflow.FLOWS.items():
        assert flow.steps[-1] == "done" and flow.title and flow.uses, kind
        assert all(s.ask for s in flow.slots if s.required), kind  # anything required has its one question
    assert workflow.kind_of("Create a bill for Rahul") == "bill"
    assert workflow.kind_of("add a new customer Priya") == "customer"
    assert workflow.kind_of("I paid 2000 for gas") == "expense"
    assert workflow.kind_of("add a shift for Ravi tomorrow") == "operation"


def test_the_step_by_step_bill_asks_one_thing_at_a_time_and_never_skips_a_yes(shop, api, cashfree):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    started = tool(owner, "workflow_start", goal="Create a bill for Rahul.", kind="bill",
                   slots={"customer": "Rahul"})
    first = nxt(started)
    # Rahul isn't a saved customer: said once, and only the first missing detail is asked.
    assert first["slot"] == "description" and "isn't saved" in first["ask"]
    assert nxt(tool(owner, "workflow_update", slots={"description": "Website maintenance"}))["slot"] == "amount_rupees"
    assert nxt(tool(owner, "workflow_update", slots={"amount_rupees": "₹5,000"}))["slot"] == "gst"
    ready = nxt(tool(owner, "workflow_update", slots={"gst": "No GST"}))
    assert ready["do"]["tool"] == "prepare_operation"
    body = ready["do"]["args"]["body"]
    assert body == {"amount_rupees": 5000.0, "description": "Website maintenance", "gst": "none",
                    "buyer_name": "Rahul"}
    with tenant_context(shop["tenant"].id):
        from sales.models import Order

        assert not Order.objects.exists()  # nothing is made by the manager itself
    made = run_do(owner, ready)[0]
    waiting = nxt(tool(owner, "workflow_update"))
    action_id = made["actions"][0]["id"]
    assert waiting["waiting_for_yes"]["action_id"] == action_id
    assert waiting["on_yes"] == {"tool": "confirm_action", "args": {"action_id": action_id}}
    with tenant_context(shop["tenant"].id):
        assert not Order.objects.exists()  # still nothing until the yes
    tool(owner, "confirm_action", action_id=action_id)
    pay = nxt(tool(owner, "workflow_update"))
    assert pay["slot"] == "payment_method" and "UPI" in pay["ask"]
    collect = nxt(tool(owner, "workflow_update", slots={"payment_method": "UPI"}))
    assert collect["do"]["tool"] == "collect_upi"
    run_do(owner, collect)
    verify = tool(owner, "workflow_update")["output"]
    assert verify["workflow"]["step"] == "verify" and "bank" in verify["next"]["wait"]
    tool(owner, "mark_upi_paid_test")  # the test QR, paid
    offer = nxt(tool(owner, "workflow_update"))
    assert offer["slot"] == "send" and "Shall I send the paid bill to Rahul" in offer["ask"]
    assert nxt(tool(owner, "workflow_update", slots={"send": "yes"}))["slot"] == "phone"
    add = nxt(tool(owner, "workflow_update", slots={"phone": "98765 43210"}))
    assert add["do"]["args"]["operation_id"] == "customers_create"  # offered as its own "Shall I?"
    assert add["do"]["args"]["body"] == {"name": "Rahul", "phone": "+919876543210"}
    added = run_do(owner, add)[0]
    tool(owner, "confirm_action", action_id=added["actions"][0]["id"])
    send = nxt(tool(owner, "workflow_update"))
    assert send["do"]["tool"] == "send_bill" and send["do"]["args"]["phone"] == "+919876543210"
    sending = run_do(owner, send)[0]
    assert nxt(tool(owner, "workflow_update"))["waiting_for_yes"]["action_id"] == sending["actions"][0]["id"]
    tool(owner, "confirm_action", action_id=sending["actions"][0]["id"])
    done = tool(owner, "workflow_update")["output"]
    assert done["workflow"]["status"] == "done" and done["next"]["say"]
    assert {"details", "prepare", "confirm", "payment", "verify"} <= set(done["workflow"]["done_steps"])


def test_one_sentence_skips_every_question_and_a_change_carries_on_from_the_right_step(shop, api, cashfree):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    goal = "Create a bill for Rahul for website maintenance, ₹5,000, no GST, and collect payment through UPI"
    first = nxt(tool(owner, "workflow_start", goal=goal))
    assert first["do"]["tool"] == "prepare_operation"  # nothing asked: it was all said
    assert first["do"]["args"]["body"]["amount_rupees"] == 5000.0
    assert first["do"]["args"]["body"]["description"] == "Website maintenance"
    made = run_do(owner, first)[0]
    # "Actually make it ₹6,000" before the yes: the waiting bill is replaced, not the whole job restarted.
    changed = nxt(tool(owner, "workflow_update", change="Actually, change the amount to ₹6,000"))
    assert [d["tool"] for d in changed["do"]] == ["cancel_action", "prepare_operation"]
    assert changed["do"][0]["args"]["action_id"] == made["actions"][0]["id"]
    assert changed["do"][1]["args"]["body"]["amount_rupees"] == 6000.0
    remade = run_do(owner, changed)[1]
    tool(owner, "confirm_action", action_id=remade["actions"][0]["id"])
    # UPI was already said: straight to the QR, no payment question.
    assert nxt(tool(owner, "workflow_update"))["do"]["tool"] == "collect_upi"
    qr = run_do(owner, nxt(tool(owner, "workflow_update")))[0]["upi"]
    assert qr["amount_paise"] == 600000
    # A change after it was saved: the open bill is changed (its own yes), and the QR follows the new total.
    after = nxt(tool(owner, "workflow_update", slots={"amount_rupees": 7000}))
    assert after["do"]["args"]["operation_id"] == "orders_partial_update"
    assert after["do"]["args"]["body"] == {"amount_rupees": 7000.0}
    change = run_do(owner, after)[0]
    assert nxt(tool(owner, "workflow_update"))["waiting_for_yes"]["action_id"] == change["actions"][0]["id"]
    done = tool(owner, "confirm_action", action_id=change["actions"][0]["id"])
    assert done["upi"]["amount_paise"] == 700000
    assert tool(owner, "workflow_update")["output"]["workflow"]["step"] == "verify"


def test_pause_resume_cancel_and_a_reconnect_picks_up_where_it_was(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    tool(owner, "workflow_start", goal="bill for ABC Company", slots={"customer": "ABC Company",
                                                                      "description": "Catering"})
    paused = tool(owner, "workflow_control", action="pause")["output"]
    assert paused["workflow"]["status"] == "paused"
    assert tool(owner, "workflow_update")["output"]["next"]["slot"] == "amount_rupees"  # an answer resumes it
    tool(owner, "workflow_control", action="pause")
    resumed = tool(owner, "workflow_control", action="resume")["output"]
    assert resumed["workflow"]["status"] == "active" and resumed["next"]["slot"] == "amount_rupees"
    # A new voice session (reconnect): the job is still there, on the same step, with what was said.
    again = api(shop["owner"], shop["tenant"])
    status = tool(again, "workflow_control", action="status")["output"]
    assert status["workflow"]["have"]["description"] == "Catering" and status["next"]["slot"] == "amount_rupees"
    made = run_do(again, nxt(tool(again, "workflow_update", slots={"amount_rupees": 1200, "gst": "add"})))[0]
    cancelled = tool(again, "workflow_control", action="cancel", reason="Not needed")["output"]
    assert cancelled["workflow"]["status"] == "cancelled"
    assert cancelled["next"]["do"] == [{"tool": "cancel_action", "args": {"action_id": made["actions"][0]["id"]}}]
    after = tool(again, "workflow_control", action="status")["output"]  # it ended: said as it ended, nothing to do
    assert after["workflow"]["status"] == "cancelled" and "already finished" in after["note"]


def test_a_saved_customer_is_offered_and_a_bill_turned_down_ends_the_job(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer

        Customer.objects.create(name="Rahul Sharma", phone="+919812343210")
    asked = nxt(tool(owner, "workflow_start", goal="bill for Rahul", slots={
        "customer": "Rahul", "description": "Cake", "amount_rupees": 900, "gst": "included"}))
    assert asked["slot"] == "use_customer" and "ending 3210" in asked["ask"]
    ready = nxt(tool(owner, "workflow_update", slots={"use_customer": "yes"}))
    assert ready["do"]["args"]["body"]["customer_phone"] == "+919812343210"
    made = run_do(owner, ready)[0]
    tool(owner, "cancel_action", action_id=made["actions"][0]["id"])  # "no"
    out = tool(owner, "workflow_update")["output"]
    assert out["workflow"]["status"] == "cancelled" and "dropped" in out["next"]["say"]


def test_customer_expense_and_task_jobs(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    cust = nxt(tool(owner, "workflow_start", goal="add a new customer", slots={"name": "Priya"}))
    assert cust["slot"] == "phone"
    prep = nxt(tool(owner, "workflow_update", slots={"phone": "9900112233"}))
    assert prep["do"]["args"] == {"operation_id": "customers_create", "body": {"name": "Priya",
                                                                               "phone": "+919900112233"},
                                  "summary": "Add Priya as a customer"}
    made = run_do(owner, prep)[0]
    tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    assert tool(owner, "workflow_update")["output"]["workflow"]["status"] == "done"

    exp = nxt(tool(owner, "workflow_start", goal="I paid ₹2,000 for the gas cylinder", kind="expense"))
    assert exp["slot"] == "category"
    prep = nxt(tool(owner, "workflow_update", slots={"category": "Gas"}))
    assert prep["do"]["args"]["operation_id"] == "money_expenses_create"
    assert prep["do"]["args"]["body"]["amount_rupees"] == 2000.0

    task = nxt(tool(owner, "workflow_start", goal="add a task", kind="task"))
    assert task["slot"] == "title"
    prep = nxt(tool(owner, "workflow_update", slots={"title": "Call the plumber", "due_time": "16:00"}))
    assert prep["do"] == {"tool": "add_task", "args": {"title": "Call the plumber", "due_time": "16:00"}}


def test_a_job_under_way_keeps_reminders_quiet(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    tool(owner, "workflow_start", goal="bill for ABC Company", slots={"customer": "ABC Company"})
    out = tool(owner, "suggestions_next", reason="after_task")["output"]
    assert out["suggestion"] is None and out["why"] == "busy"
    tool(owner, "workflow_control", action="cancel")
    assert tool(owner, "suggestions_next", reason="after_task")["output"]["why"] != "busy"


def test_another_bill_made_meanwhile_is_not_this_jobs_and_a_new_number_is_never_swapped_for_a_saved_one(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer

        Customer.objects.create(name="Rahul Naidu", phone="+919934884421")
    tool(owner, "workflow_start", goal="bill for Rahul", slots={"customer": "Rahul", "description": "Website",
                                                                "amount_rupees": 5000, "gst": "none"})
    ready = nxt(tool(owner, "workflow_update", slots={"use_customer": False}))
    made = run_do(owner, ready)[0]
    tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    # Meanwhile a table's bill of menu items is started and dropped: the job still knows its own bill.
    other = tool(owner, "create_bill", items=[{"name": "Filter coffee"}])
    tool(owner, "cancel_action", action_id=other["actions"][0]["id"])
    status = tool(api(shop["owner"], shop["tenant"]), "workflow_control", action="status")["output"]
    assert status["workflow"]["step"] == "payment" and status["workflow"]["bill_id"]
    # A number said for this bill that isn't the saved Rahul's: the saved one is never used instead.
    tool(owner, "workflow_start", goal="bill for Rahul", slots={"customer": "Rahul", "description": "Logo",
                                                                "amount_rupees": 900, "gst": "none"})
    ready = nxt(tool(owner, "workflow_update", slots={"use_customer": True, "phone": "90000 00123"}))
    assert ready["do"]["args"]["body"]["customer_phone"] == "+919000000123"
    assert ready["do"]["args"]["body"]["buyer_name"] == "Rahul"


def test_an_expense_said_in_everyday_words_gets_a_category_and_keeps_the_words(shop, api):  # noqa: F811
    from money.models import ExpenseCategory

    owner = api(shop["owner"], shop["tenant"])
    # "Record an expense of ₹50 for tea for staff, paid in cash": the purpose came as 'description', not a category.
    prep = nxt(tool(owner, "workflow_start", goal="Record an expense of 50 rupees for tea for staff, paid in cash",
                    kind="expense", slots={"amount_rupees": 50, "description": "tea for staff", "paid_by": "cash"}))
    body = prep["do"]["args"]["body"]
    assert prep["do"]["args"]["operation_id"] == "money_expenses_create" and body["amount_rupees"] == 50.0
    with tenant_context(shop["tenant"].id):
        assert ExpenseCategory.objects.get(id=body["category"]).main == "supplies"
    assert body["note"] == "tea for staff" and body["paid_by"] == "cash"


def test_a_bill_said_with_its_amount_in_one_breath_goes_straight_to_the_preview(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    # "Create a bill for ABC Traders for ₹5,000 with GST, collect by UPI": nothing left to ask, not even what it's for.
    prep = nxt(tool(owner, "workflow_start", goal="Create a bill for ABC Traders for 5,000 rupees with GST, collect by UPI",
                    kind="bill", slots={"customer": "ABC Traders", "amount_rupees": 5000, "gst": "add",
                                        "payment_method": "upi"}))
    assert prep.get("slot") != "description", prep
    assert prep["do"]["args"]["operation_id"] == "orders_amount_create"
    assert prep["do"]["args"]["body"]["amount_rupees"] == 5000.0 and prep["do"]["args"]["body"]["gst"] == "add"
    # Without an amount, the step-by-step bill still asks what it is for first.
    first = nxt(tool(owner, "workflow_start", goal="bill for Rahul", kind="bill", slots={"customer": "Rahul"}))
    assert first.get("slot") in ("description", None)


def test_a_bill_job_ends_when_its_bill_is_refunded_in_full(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    ready = nxt(tool(owner, "workflow_start", goal="bill ABC Traders 500 no GST", kind="bill",
                     slots={"customer": "ABC Traders", "amount_rupees": 500, "gst": "none"}))
    made = run_do(owner, ready)[0]
    tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    order_id = made["actions"][0]["params"].get("order") or tool(owner, "read", operation_id="orders_open_list")[
        "output"]["rows"][0]["id"]
    paid = tool(owner, "take_payment", method="cash", _focus_bill=order_id)
    tool(owner, "confirm_action", action_id=paid["actions"][0]["id"])
    refund = tool(owner, "prepare_operation", operation_id="orders_refund_create", path_params={"id": order_id},
                  body={"full": True, "method": "cash", "reason": "Test"}, summary="Refund it")
    tool(owner, "confirm_action", action_id=refund["actions"][0]["id"])
    status = tool(owner, "workflow_update")["output"]
    assert status.get("workflow") is None or status["workflow"]["status"] != "active", status
