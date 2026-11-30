"""Billing by voice in Focus mode: make the bill, its UPI QR shows at once, and paying it closes the bill by UPI."""

import pytest

from core.context import tenant_context

from .test_sales import shop  # noqa: F401
from .test_upi import cashfree  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db


def test_a_voice_bill_shows_its_qr_and_closes_itself_when_paid(shop, api, cashfree):  # noqa: F811
    from sales.models import Order, Payment

    owner = api(shop["owner"], shop["tenant"])
    made = tool(owner, "create_bill", items=[{"name": "Masala dosa", "qty": 2}])
    yes = tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    hold = yes["actions"][0]
    assert hold["status"] == "done"
    # Saved: the payment question comes next (only the methods the business has); no QR until they choose UPI.
    assert "upi" not in yes and "how they'd like to receive" in yes["output"]["next"]
    assert yes["output"]["payment_methods"] == ["cash", "upi", "card"]  # no udhaar: the bill has no customer
    assert [o["method"] for o in yes["bill_details"]["pay_options"]] == ["cash", "upi", "card"]
    shown = tool(owner, "collect_upi")  # "UPI": no second yes, a QR moves no money
    qr = shown["upi"]
    assert qr["status"] == "pending" and qr["qr"].startswith("data:image/png") and qr["sandbox"] is True
    assert qr["amount_paise"] == hold["params"]["total_paise"] and qr["order"] == hold["params"]["order"]
    assert "on the screen" in shown["output"]["note"]

    assert tool(owner, "settle_upi", payment=qr["id"], order=qr["order"])["output"]["error"] == "Not paid yet."
    assert owner.post(f"/api/payments/upi/{qr['id']}/simulate/").json()["status"] == "paid"
    paid = tool(owner, "settle_upi", payment=qr["id"], order=qr["order"])
    assert paid["output"]["status"] == "paid" and paid["output"]["bill_number"]
    # The final bill on its card, and the offer to send it, without being asked.
    assert paid["bill_details"]["status"] == "paid" and paid["bill_details"]["bill_url"]
    assert "Shall I send the paid bill" in paid["output"]["next"]
    settle = paid["actions"][0]
    assert settle["kind"] == "settle_bill" and settle["status"] == "done" and settle["params"]["method"] == "upi"
    with tenant_context(shop["tenant"].id):
        order = Order.objects.get(id=qr["order"])
        assert order.status == Order.Status.PAID
        payment = Payment.objects.get(order=order)
        assert payment.method == "upi" and payment.reference == "UPI 411234567890"
    # Seen paid twice (two checks in flight): the bill is closed once.
    assert tool(owner, "settle_upi", payment=qr["id"], order=qr["order"])["output"]["status"] == "already_settled"


def test_collect_upi_for_an_open_bill_and_a_qr_that_cant_be_made(shop, api, cashfree, monkeypatch):  # noqa: F811
    from sales import upi

    owner = api(shop["owner"], shop["tenant"])
    assert "error" in tool(owner, "collect_upi")["output"]  # no open bill yet
    made = tool(owner, "create_bill", items=[{"name": "Masala dosa"}])

    def down(*args, **kwargs):
        raise upi.UpiUnavailable("gateway down")

    monkeypatch.setattr(upi, "_call", down)
    yes = tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    assert yes["actions"][0]["status"] == "done" and "upi" not in yes  # the bill is made either way
    failed = tool(owner, "collect_upi")
    assert "can't be made" in failed["output"]["error"] and "cash or card" in failed["output"]["note"]


def test_the_screen_answers_its_own_tools(shop, api):  # noqa: F811
    from ai import realtime

    listed = [t["name"] for t in realtime.tool_specs()]
    names = set(listed)
    assert {"collect_upi", "mark_upi_paid_test", "cancel_upi_qr", "answer_drafts", "open_screen"} <= names
    assert listed.count("open_screen") == 1  # Focus's own (asks first), not the chat's (opens at once)
    assert "fill_bill" not in names and "settle_upi" not in names  # settle_upi: only the screen calls it, once paid
    owner = api(shop["owner"], shop["tenant"])
    assert "error" in tool(owner, "mark_upi_paid_test")["output"]
