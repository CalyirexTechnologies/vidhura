"""The owner's billing flow in Focus, end to end on the server: a customer added mid-bill is put on that bill (so the
paid bill can be sent to them), "take payment" and "send it" act on the bill in front, a paid bill is never deleted
(a refund is offered), an emailed bill goes the tracked way and says it was held, and a kitchen ticket's step is said
as it really is."""

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db


def _yes(owner, made):
    assert made["output"].get("status") == "waiting_for_confirmation", made["output"]
    done = tool(owner, "confirm_action", action_id=made["actions"][0]["id"])
    assert done["output"]["status"] == "done", done["output"]
    return done


def _amount_bill(owner, rupees=5000, **body):
    return _yes(owner, tool(owner, "prepare_operation", operation_id="orders_amount_create",
                            summary=f"Bill ₹{rupees}", body={"amount_rupees": rupees, **body}))


def test_a_customer_added_mid_bill_is_put_on_it_and_the_paid_bill_can_be_sent(shop, api):  # noqa: F811
    from sales.models import Order

    owner = api(shop["owner"], shop["tenant"])
    made = _amount_bill(owner, buyer_name="Rahul Verma", description="Website maintenance")
    bill_id = made["bill_details"]["id"]
    # "None found: shall I add Rahul?" "Yes, 90000 03210".
    added = _yes(owner, tool(owner, "prepare_operation", operation_id="customers_create",
                             body={"name": "Rahul Verma", "phone": "90000 03210"}, summary="Add Rahul Verma"))
    assert "Rahul is now on this bill" in added["output"]["bill_linked"]
    assert added["bill_details"]["id"] == bill_id and added["bill_details"]["customer_phone_end"] == "3210"
    with tenant_context(shop["tenant"].id):
        order = Order.objects.get(id=bill_id)
        assert order.customer_id and order.customer.phone == "+919000003210" and order.total_paise == 500000
    paid = _yes(owner, tool(owner, "take_payment", method="cash", _focus_bill=bill_id))
    assert paid["bill_details"]["status"] == "paid" and "number ending 3210" in paid["output"]["next"]
    preview = tool(owner, "read", operation_id="messages_bill_preview_retrieve", query={"channel": "whatsapp"},
                   _focus_bill=bill_id)
    assert "has no customer" not in str(preview["output"]) and preview["visual"]["type"] == "message_preview"


def test_a_customer_for_someone_else_is_not_put_on_the_bill(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    made = _amount_bill(owner, buyer_name="ABC Company")
    added = _yes(owner, tool(owner, "prepare_operation", operation_id="customers_create",
                             body={"name": "Ravi", "phone": "90000 04444"}, summary="Add Ravi"))
    from sales.models import Order

    assert "bill_linked" not in added["output"]
    with tenant_context(shop["tenant"].id):
        assert Order.objects.get(id=made["bill_details"]["id"]).customer_id is None


def test_take_payment_and_send_act_on_the_bill_in_front(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    first = _amount_bill(owner, 700, buyer_name="First")["bill_details"]["id"]
    _amount_bill(owner, 900, buyer_name="Second")  # the latest one worked on, but not the one in front
    asked = tool(owner, "take_payment", method="cash", _focus_bill=first)
    assert asked["actions"][0]["params"]["order"] == first and "₹700" in asked["actions"][0]["summary"]
    _yes(owner, asked)
    sent = tool(owner, "send_bill", phone="9000000001", _focus_bill=first)
    assert sent["actions"][0]["params"]["order"] == first
    tool(owner, "cancel_action", action_id=sent["actions"][0]["id"])


def test_a_paid_bill_is_not_deleted_and_a_refund_is_offered(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    bill_id = _amount_bill(owner, 1200, buyer_name="ABC Company")["bill_details"]["id"]
    _yes(owner, tool(owner, "take_payment", method="cash", _focus_bill=bill_id))
    refused = tool(owner, "prepare_operation", operation_id="orders_void_create", body={"reason": "Not needed"},
                   _focus_bill=bill_id, summary="Delete this draft")
    err = refused["output"]["error"]
    assert "already paid" in err and "orders_refund_create" in err and "full true" in err and "method cash" in err
    assert not refused["actions"]
    refund = tool(owner, "prepare_operation", operation_id="orders_refund_create", _focus_bill=bill_id,
                  body={"full": True, "method": "cash", "reason": "Focus voice test"}, summary="Refund it all")
    assert refund["output"]["status"] == "waiting_for_confirmation" and refund["output"]["money"] is True
    tool(owner, "cancel_action", action_id=refund["actions"][0]["id"])


def test_an_open_draft_is_still_dropped_after_a_yes(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    bill_id = _amount_bill(owner, 300, buyer_name="ABC Company")["bill_details"]["id"]
    dropped = _yes(owner, tool(owner, "prepare_operation", operation_id="orders_void_create",
                               body={"reason": "Focus voice test"}, _focus_bill=bill_id, summary="Delete this draft"))
    assert dropped["bill_details"]["status"] == "void"


def test_email_by_voice_goes_the_tracked_way_and_says_held(shop, api, settings):  # noqa: F811
    from customers.models import Customer
    from messaging.models import CustomerMessage

    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "", ""
    owner = api(shop["owner"], shop["tenant"])
    bill_id = _amount_bill(owner, 2000, buyer_name="Rahul", customer_phone="9000005555")["bill_details"]["id"]
    _yes(owner, tool(owner, "take_payment", method="cash", _focus_bill=bill_id))
    # The model reached for the old email operation: it is prepared as the tracked send instead.
    asked = tool(owner, "prepare_operation", operation_id="orders_email_bill_create", path_params={"id": "it"},
                 body={"email": "rahul@example.com"}, recipients="rahul@example.com", _focus_bill=bill_id,
                 summary="Email Rahul his bill")
    params = asked["actions"][0]["params"]
    assert params["operation_id"] == "messages_send_bill_create"
    assert params["body"] == {"order": bill_id, "channel": "email", "to": "rahul@example.com"}
    failed = tool(owner, "confirm_action", action_id=asked["actions"][0]["id"])["output"]
    assert "Not sent" in failed["error"] and "SMTP" in failed["error"]  # held, never "sent"
    with tenant_context(shop["tenant"].id):
        rahul = Customer.objects.get(phone="+919000005555")
        assert rahul.email == "rahul@example.com"  # the address they dictated is kept on his record
        msg = CustomerMessage.objects.get(customer=rahul, channel="email")
        assert msg.status == "held"


def test_a_kitchen_ticket_step_is_said_as_it_really_is(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    held = bill(cashier, shop, [line(shop, "Masala dosa")], hold=True).json()["order"]
    ticket = cashier.post(f"/api/orders/{held['id']}/send-to-kitchen/").json()
    assert ticket["status"] == "new"
    asked = tool(owner, "prepare_operation", operation_id="kitchen_tickets_advance_create",
                 path_params={"id": ticket["id"]}, summary=f"Mark KOT {ticket['number']} ready")
    assert asked["output"]["summary"].startswith(f"Move KOT {ticket['number']}")
    assert asked["output"]["summary"].endswith("from new to preparing") and "ready" not in asked["output"]["summary"]
    done = _yes(owner, asked)
    assert "preparing" in done["output"]["result"]


def test_the_voice_rules_for_cancel_cash_and_language_are_in_the_prompt():
    from ai import bills

    assert "nothing waiting to cancel" in bills.PROMPT and "never void a bill for it" in bills.PROMPT
    assert "never ask the method again" in bills.PROMPT
    assert "never an English 'Shall I?'" in bills.PROMPT


def test_todays_report_is_a_card_and_its_email_says_held(shop, api, settings):  # noqa: F811
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "", ""
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "cash", "amount_paise": 11000}])
    report = tool(owner, "read", operation_id="home_eod_report_retrieve")
    assert report["visual"]["type"] == "eod_report" and "html" not in report["visual"]["data"]
    assert "Want the detailed report by email?" in report["output"]["note"]
    now = owner.get("/api/home/digest/settings/").json()
    put = owner.put("/api/home/digest/settings/", {"is_active": now["is_active"], "times": now["times"],
                                                   "email": "owner@example.com"}, format="json")
    assert put.status_code == 200, put.json()
    asked = tool(owner, "prepare_operation", operation_id="home_eod_report_email_create", body={},
                 recipients="owner@example.com", summary="Email today's report to owner@example.com")
    assert asked["output"]["sends_messages"] == "email"
    done = tool(owner, "confirm_action", action_id=asked["actions"][0]["id"])["output"]
    said = str(done).lower()
    assert "held" in said or "preview" in said or "isn't set up" in said  # never "sent" while email isn't set up
    assert "delivered" not in said


def test_a_bill_number_finds_the_bill_and_the_preview_says_what_to_send_with(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    assert owner.patch("/api/sales/settings/", {"whatsapp_bills": False}, format="json").status_code == 200
    made = _amount_bill(owner, 650, buyer_name="Meena", customer_phone="9000006666")
    paid = _yes(owner, tool(owner, "take_payment", method="cash", _focus_bill=made["bill_details"]["id"]))
    number = paid["bill_details"]["bill_number"]
    # "Send bill INDI/…/01779": a bill number, not an id, finds that bill (it used to fail the read).
    shown = tool(owner, "read", operation_id="messages_bill_preview_retrieve",
                 query={"channel": "whatsapp", "order": number})["output"]
    send = shown["send_with"]
    assert send["order"] == made["bill_details"]["id"] and send["channel"] == "whatsapp"
    assert len(send["fingerprint"]) == 12 and "send_with" in shown["note"]
    # A made-up fingerprint is left out rather than failing the send as "changed".
    asked = tool(owner, "prepare_operation", operation_id="messages_send_bill_create", recipients="Meena",
                 body={"order": number, "channel": "whatsapp", "to": "1", "fingerprint": "preview"}, summary="Send it")
    body = asked["actions"][0]["params"]["body"]
    assert body["order"] == made["bill_details"]["id"] and "fingerprint" not in body
    tool(owner, "cancel_action", action_id=asked["actions"][0]["id"])


def test_a_whatsapp_campaign_is_drafted_on_the_screen_saved_on_yes_listed_and_cancelled(shop, api):  # noqa: F811
    from customers.models import Customer
    from marketing.models import Campaign

    with tenant_context(shop["tenant"].id):
        Customer.objects.create(name="Asha", phone="+919000000801", marketing_opt_in=True)
        Customer.objects.create(name="Bina", phone="+919000000802", marketing_opt_in=True)
        Customer.objects.create(name="Chitra", phone="+919000000803")
    owner = api(shop["owner"], shop["tenant"])
    # "Start a WhatsApp campaign for tiramisu, limited time for afternoon cravings": the draft is up at once.
    made = tool(owner, "prepare_operation", operation_id="marketing_campaigns_create", summary="Tiramisu afternoons",
                body={"name": "Tiramisu afternoons", "channel": "whatsapp", "audience": "all",
                      "message": "Hi {name}, tiramisu at ₹180, this afternoon only."})
    draft = made["visual"]
    assert draft["type"] == "campaign_draft" and draft["data"]["channel"] == "whatsapp"
    assert draft["data"]["audience"]["eligible"] == 2 and draft["data"]["audience"]["no_consent"] == 1
    assert "2 customers on WhatsApp" in made["output"]["reach"] and "1 haven't said yes" in made["output"]["reach"]
    with tenant_context(shop["tenant"].id):
        assert not Campaign.objects.exists()  # nothing saved before the yes
    done = _yes(owner, made)
    assert done["visual"]["type"] == "campaign" and done["visual"]["data"]["status"] == "draft"
    assert "nothing was sent" in done["output"]["note"]
    with tenant_context(shop["tenant"].id):
        campaign = Campaign.objects.get()
        assert campaign.status == "draft" and campaign.sent_count == 0 and campaign.audience_size == 2
    listed = tool(owner, "read", operation_id="marketing_campaigns_list")
    assert listed["visual"]["type"] == "campaigns" and listed["visual"]["data"]["count"] == 1
    gone = _yes(owner, tool(owner, "prepare_operation", operation_id="marketing_campaigns_cancel_create",
                            path_params={"id": str(campaign.id)}, summary="Cancel the tiramisu campaign"))
    assert gone["visual"]["type"] == "campaign" and gone["visual"]["data"]["status"] == "cancelled"


def test_a_whatsapp_campaign_nobody_can_get_is_refused_before_the_yes(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    made = tool(owner, "prepare_operation", operation_id="marketing_campaigns_create", summary="Regulars offer",
                body={"name": "Regulars", "channel": "whatsapp", "audience": "regular", "message": "Hi {name}"})
    assert "said yes to offers" in made["output"]["error"] and not made["actions"] and made["visual"] is None
    email_only = tool(owner, "prepare_operation", operation_id="marketing_campaigns_create", summary="Subscribers",
                      body={"name": "Subs", "channel": "whatsapp", "audience": "subscribers", "message": "Hi"})
    assert "goes to one of these groups" in email_only["output"]["error"] and not email_only["actions"]


def test_the_campaign_service_timing_and_report_rules_are_in_the_prompt():
    import inspect

    from ai import realtime

    text = realtime.REPORTS_PROMPT
    assert "prepare_operation marketing_campaigns_create at once" in text and "never ask who should get it" in text
    assert "read marketing_campaigns_list (a card)" in text and "not to chosen people" in text
    assert "'the end of day report'" in text
    assert "read vision_timings_retrieve" in inspect.getsource(realtime.instructions)


def test_a_task_for_a_team_member_a_reminder_for_next_week_and_marking_it_done(shop, api):  # noqa: F811
    from datetime import timedelta

    from django.utils import timezone

    from tasks.models import Task

    owner = api(shop["owner"], shop["tenant"])
    # "Add a task for the manager: clean the coffee machine by 4 pm today."
    made = tool(owner, "add_task", title="Clean the coffee machine", due_time="16:00", assignee="Manager")
    assert "for Manager" in made["actions"][0]["summary"] and "by 16:00" in made["actions"][0]["summary"]
    _yes(owner, made)
    with tenant_context(shop["tenant"].id):
        task = Task.objects.get(title="Clean the coffee machine")
        assert task.assignee_member_id == shop["manager_member"].id
        assert timezone.localtime(task.due_at).strftime("%H:%M") == "16:00" and task.status == "open"
    # "Remind me to renew the FSSAI licence next week."
    day = (timezone.localdate() + timedelta(days=7)).isoformat()
    _yes(owner, tool(owner, "add_task", title="Renew the FSSAI licence", due_date=day))
    with tenant_context(shop["tenant"].id):
        reminder = Task.objects.get(title="Renew the FSSAI licence")
        assert timezone.localtime(reminder.due_at).date().isoformat() == day
        assert reminder.run_date == timezone.localdate()  # on the list now, due next week
    nobody = tool(owner, "add_task", title="Sweep", assignee="Zebedee")
    assert "No one on the team matches" in nobody["output"]["error"] and not nobody["actions"]
    # "Mark it done."
    _yes(owner, tool(owner, "prepare_operation", operation_id="tasks_progress_create",
                     path_params={"id": str(task.id)}, body={"all_done": True}, summary="Mark it done"))
    with tenant_context(shop["tenant"].id):
        task.refresh_from_db()
        assert task.status == "done"
