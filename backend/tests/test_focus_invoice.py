"""The spoken invoice in Focus mode: a bill for an amount, changed while open (its UPI QR swapped for the new total),
read back, paid or dropped, always on "the bill" the person means, and never twice on a double yes."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.context import tenant_context

from .test_sales import shop  # noqa: F401
from .test_upi import cashfree  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db


def _yes(owner, made):
    assert made["output"].get("status") == "waiting_for_confirmation", made["output"]
    done = tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    assert done["output"]["status"] == "done", done["output"]
    return done


def _amount_bill(owner, rupees=5000, **body):
    return _yes(owner, tool(owner, "prepare_operation", operation_id="orders_amount_create",
                            summary=f"Bill ABC Company ₹{rupees}",
                            body={"amount_rupees": rupees, "buyer_name": "ABC Company", **body}))


def _qr_status(tenant, qr_id):
    from sales.models import OnlinePayment

    with tenant_context(tenant.id):
        return OnlinePayment.objects.get(id=qr_id).status


def test_the_amount_bill_gets_its_qr_and_a_new_one_when_the_amount_changes(shop, api, cashfree):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    made = _amount_bill(owner)
    bill_id = made["bill_details"]["id"]
    assert "upi" not in made and made["output"]["payment_methods"] and made["output"]["bill"]["total_rupees"] == 5000
    # Changed before any QR: still just the payment question.
    early = _yes(owner, tool(owner, "prepare_operation", operation_id="orders_partial_update",
                             body={"description": "Website maintenance"}, summary="Say what it is for"))
    assert "upi" not in early and "receive it" in early["output"]["next"]
    first = tool(owner, "collect_upi")["upi"]  # they chose UPI
    assert first["order"] == bill_id and first["amount_paise"] == 500000 and first["status"] == "pending"
    shown = tool(owner, "read", operation_id="orders_details_retrieve")
    assert shown["bill_details"]["upi"][0]["status"] == "pending"  # the card shows the QR waiting

    # "Make it ₹12,000": the QR for ₹5,000 is withdrawn and a new one for the new total goes up.
    changed = _yes(owner, tool(owner, "prepare_operation", operation_id="orders_partial_update",
                               body={"amount_rupees": 12000}, summary="Make it ₹12,000"))  # no id: the current bill
    second = changed["upi"]
    assert second["id"] != first["id"] and second["amount_paise"] == 1200000 and second["order"] == bill_id
    assert "old QR was withdrawn" in changed["output"]["upi_qr"]
    assert _qr_status(shop["tenant"], first["id"]) == "cancelled"
    assert changed["bill_details"]["total_paise"] == 1200000

    # A change that leaves the total alone keeps the same QR; so does "show the QR again".
    renamed = _yes(owner, tool(owner, "prepare_operation", operation_id="orders_partial_update",
                               body={"buyer_name": "ABC Company Pvt Ltd"}, summary="Rename the buyer"))
    assert renamed["upi"]["id"] == second["id"] and renamed["upi"]["reused"] is True
    again = tool(owner, "collect_upi")
    assert again["upi"]["id"] == second["id"] and "same QR" in again["output"]["note"]
    assert _qr_status(shop["tenant"], second["id"]) == "pending"


def test_it_and_the_bill_mean_the_current_bill(shop, api, cashfree):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    abc = _amount_bill(owner)["bill_details"]["id"]
    xyz = _amount_bill(owner, 800, buyer_name="XYZ Traders")["bill_details"]["id"]

    # No screen: the bill this person last worked on by voice.
    asked = tool(owner, "prepare_operation", operation_id="orders_partial_update", path_params={"id": "it"},
                 body={"amount_rupees": 900}, summary="Make it ₹900")
    assert xyz in asked["actions"][0]["params"]["path"]
    assert any(r["key"] == "id" and "XYZ Traders" in r["value"] for r in asked["actions"][0]["params"]["rows"])
    tool(owner, "cancel_action", action_id=asked["actions"][0]["id"])
    # The Focus screen says which bill card is in front: that one wins.
    asked = tool(owner, "prepare_operation", operation_id="orders_partial_update", _focus_bill=abc,
                 body={"gst": "add"}, summary="Add GST")
    assert abc in asked["actions"][0]["params"]["path"]
    tool(owner, "cancel_action", action_id=asked["actions"][0]["id"])

    # "Show me the payment details": the bill card, and that bill is the current one.
    shown = tool(owner, "read", operation_id="orders_details_retrieve", _focus_bill=abc)
    assert shown["bill_details"]["id"] == abc and shown["bill_details"]["customer_name"] == "ABC Company"
    assert "current bill" in shown["output"]["note"]
    latest = tool(owner, "read", operation_id="orders_details_retrieve", path_params={"id": "latest"})
    assert latest["bill_details"]["id"] == xyz

    # Pending bills and the last transactions come as cards too.
    pending = tool(owner, "read", operation_id="orders_open_list")
    assert pending["visual"]["type"] == "open_bills" and pending["visual"]["data"]["count"] == 2
    txns = tool(owner, "read", operation_id="sales_transactions_list", query={"limit": 5})
    assert txns["visual"]["type"] == "transactions"


def test_a_spoken_yes_never_marks_upi_paid_and_cash_withdraws_the_qr(shop, api, cashfree):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    made = _amount_bill(owner)
    made["upi"] = tool(owner, "collect_upi")["upi"]
    refused = tool(owner, "prepare_operation", operation_id="orders_pay_create", body={"method": "upi"},
                   summary="Mark it paid by UPI")
    assert "collect_upi" in refused["output"]["error"] and not refused["actions"]
    assert "collect_upi" in tool(owner, "take_payment", method="upi")["output"]["note"]

    # Cash for the current bill (it sends nobody a message unless the bill has a number): the QR goes.
    paid = _yes(owner, tool(owner, "prepare_operation", operation_id="orders_pay_create", body={"method": "cash"},
                            summary="Take ₹5,000 in cash"))
    assert paid["bill_details"]["status"] == "paid" and paid["output"]["bill"]["bill_number"]
    assert "Shall I send the paid bill" in paid["output"]["next"]
    assert _qr_status(shop["tenant"], made["upi"]["id"]) == "cancelled"
    assert "upi" not in paid  # no QR for a paid bill


def test_delete_this_draft_voids_the_current_bill_after_a_yes(shop, api, cashfree):  # noqa: F811
    from sales.models import Order

    owner = api(shop["owner"], shop["tenant"])
    made = _amount_bill(owner)
    made["upi"] = tool(owner, "collect_upi")["upi"]
    asked = tool(owner, "prepare_operation", operation_id="orders_void_create", body={"reason": "Focus voice test"},
                 summary="Drop ABC Company's draft bill")
    with tenant_context(shop["tenant"].id):
        assert Order.objects.get(id=made["bill_details"]["id"]).status == "open"  # nothing yet: it waits for a yes
    dropped = _yes(owner, asked)
    assert dropped["bill_details"]["status"] == "void"
    assert _qr_status(shop["tenant"], made["upi"]["id"]) == "cancelled"


def test_a_double_yes_takes_the_lock_and_does_it_once(shop, api, cashfree):  # noqa: F811
    from sales.models import Order

    owner = api(shop["owner"], shop["tenant"])
    made = tool(owner, "prepare_operation", operation_id="orders_amount_create", summary="Bill ABC Company ₹5,000",
                body={"amount_rupees": 5000, "buyer_name": "ABC Company"})
    action_id = made["actions"][0]["id"]
    with CaptureQueriesContext(connection) as queries:
        assert tool(owner, "confirm_action", action_id=action_id)["output"]["status"] == "done"
    # The yes reads the action FOR UPDATE: a second yes at the same moment waits, then finds it decided.
    assert any("FOR UPDATE" in q["sql"] and "ai_pendingaction" in q["sql"] for q in queries.captured_queries)
    again = tool(owner, "confirm_action", action_id=action_id)["output"]  # "approve it" again
    assert "already decided" in again["error"] and again["status"] == "done" and "nothing was done again" in again["note"]
    assert "upi" not in tool(owner, "confirm_action", action_id=action_id)  # and no second QR either
    with tenant_context(shop["tenant"].id):
        assert Order.objects.exclude(status="void").count() == 1

    # "Approve it" with an id that isn't waiting: told what is waiting, never confirmed blindly.
    waiting = tool(owner, "prepare_operation", operation_id="orders_partial_update", body={"gst": "add"},
                   summary="Add GST")
    wrong = tool(owner, "confirm_action", action_id="approve-it")["output"]
    assert wrong["error"] == "No such pending action."
    assert wrong["waiting"][0]["action_id"] == waiting["actions"][0]["id"]


def test_the_floor_answers_free_and_cleaning_together(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    out = tool(owner, "floor_and_checklists")["output"]
    assert out["headline"].startswith("Free now:") and "cleaned" in out["headline"]
    assert isinstance(out["free_tables"], list)


def test_cash_by_voice_then_the_bill_offered_and_sent_honestly(shop, api, monkeypatch):  # noqa: F811
    from messaging import wpp

    owner = api(shop["owner"], shop["tenant"])
    made = _amount_bill(owner, 3000, customer_phone="9000000001")
    assert "udhaar" in made["output"]["payment_methods"]  # a known customer can pay later
    paid = _yes(owner, tool(owner, "take_payment", method="cash"))  # "Have you received it in cash?" "Yes"
    assert paid["bill_details"]["status"] == "paid" and paid["bill_details"]["payments"][0]["method"] == "cash"
    assert "number ending 0001" in paid["output"]["next"]

    # The demo allow-list holds a made-up number back: the card and Vidhura say "held", never "sent".
    monkeypatch.setattr("messaging.service.wpp_live", lambda: True)
    monkeypatch.setattr(wpp, "_cfg", lambda: {"ALLOW_ONLY": {"9449000000"}})
    sent = _yes(owner, tool(owner, "send_bill"))
    action = sent["actions"][0]
    assert action["params"]["delivery"] == "held" and action["params"]["sent"] is False
    assert action["params"]["wa_url"] == "" and "Held back" in sent["output"]["delivery"]
    assert "Held back" in action["result"]


def test_part_now_and_the_rest_on_udhaar(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    made = _amount_bill(owner, 5000, customer_phone="9000000002")
    total = made["bill_details"]["total_paise"] // 100
    split = _yes(owner, tool(owner, "prepare_operation", operation_id="orders_pay_create",
                             summary="Rs 3,000 now, the rest later",
                             body={"payments": [{"method": "cash", "amount_rupees": 3000},
                                                {"method": "udhaar", "amount_rupees": total - 3000}]}))
    methods = sorted(p["method"] for p in split["bill_details"]["payments"])
    assert split["bill_details"]["status"] == "paid" and methods == ["cash", "udhaar"]
