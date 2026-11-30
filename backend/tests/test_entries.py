"""Give it to Vidhura: anything in, drafts out; the person edits and approves; it lands in the right place."""

import pytest

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_one_message_becomes_drafts_that_save_through_the_normal_screens(shop, api, model):  # noqa: F811
    script, calls = model
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    owner.post("/api/inventory/items/", {"name": "Sugar", "unit": "kg"}, format="json")
    owner.post("/api/inventory/suppliers/", {"name": "Metro Cash & Carry"}, format="json")
    kinds = {k["key"]: k for k in owner.get("/api/ai/entries/kinds/").json()["kinds"]}
    assert kinds["expense"]["allowed"] is True and any(f["type"] == "lines" for f in kinds["stock_purchase"]["fields"])
    assert {k["key"]: k for k in cashier.get("/api/ai/entries/kinds/").json()["kinds"]}["expense"]["allowed"] is False

    script.append(reply([Block(type="tool_use", id="t1", name="prepare_records", input={"records": [
        {"kind": "stock_purchase", "values": {"supplier": "Metro", "invoice_number": "M-55", "lines": [
            {"stock_item": "Sugar (kg)", "qty": 10, "amount_rupees": 0, "amount_paise": 450}]}},
        {"kind": "expense", "values": {"vendor": "Raju Electricals", "amount_paise": 1200, "group": "repairs",
                                       "note": "Fan repair"}},
        {"kind": "menu_item", "values": {"name": "Cold brew", "price_paise": 180, "category": "Beverages",
                                         "tax_bp": "5%"}},
        {"kind": "customer", "values": {"phone": "98450 11111", "name": "Anita", "birthday": "14/02"}},
    ]})], "tool_use"))
    r = owner.post("/api/ai/entries/read/", {"text": "Bought 10 kg sugar from Metro for 450, bill M-55. Paid Raju "
                                             "Electricals 1200 for the fan. New drink cold brew 180. Anita 98450 11111 "
                                             "birthday 14 Feb."}, format="json")
    assert r.status_code == 201, r.json()
    drafts = {d["kind"]: d for d in r.json()}
    assert set(drafts) == {"stock_purchase", "expense", "menu_item", "customer"}
    assert "Sugar (kg)" in calls[0]["system"] or "Sugar" in calls[0]["system"]  # the AI sees the stock list
    purchase = drafts["stock_purchase"]
    assert purchase["data"]["lines"][0]["stock_item"] and purchase["data"]["supplier"]  # names matched to records
    assert purchase["data"]["lines"][0]["amount_paise"] == 45000 and purchase["data"]["post_now"] is True
    assert drafts["expense"]["data"]["amount_paise"] == 120000 and drafts["menu_item"]["data"]["tax_bp"] == "500"
    assert len(owner.get("/api/ai/entries/").json()) == 4 and cashier.get("/api/ai/entries/").json() == []

    # The person fixes a number before approving.
    edited = {**drafts["expense"]["data"], "amount_paise": 125000}
    saved = owner.post(f"/api/ai/entries/{drafts['expense']['id']}/?action=approve", {"data": edited},
                       format="json").json()
    assert saved["status"] == "saved" and saved["href"].startswith("/app/money")
    bad = {**drafts["customer"]["data"], "phone": "12"}
    r = owner.post(f"/api/ai/entries/{drafts['customer']['id']}/?action=approve", {"data": bad}, format="json")
    assert r.status_code == 400 and r.json()["errors"]  # the normal screen's own check refused it
    owner.patch(f"/api/ai/entries/{drafts['customer']['id']}/", {"data": drafts["customer"]["data"]}, format="json")
    both = owner.post("/api/ai/entries/approve-all/", {"ids": [drafts["stock_purchase"]["id"],
                                                               drafts["customer"]["id"], drafts["menu_item"]["id"]]},
                      format="json").json()
    assert len(both["saved"]) == 3 and both["failed"] == []
    with tenant_context(shop["tenant"].id):
        from catalog.models import Item
        from customers.models import Customer
        from inventory.models import Purchase
        from money.models import Expense

        assert Expense.objects.get(vendor="Raju Electricals").amount_paise == 125000
        p = Purchase.objects.get(invoice_number="M-55")
        assert p.status == "posted" and p.total_paise == 45000  # stock added because "add to stock now" was on
        assert Item.objects.get(name="Cold brew").tax_bp == 500
        c = Customer.objects.get(name="Anita")
        assert (c.birthday_day, c.birthday_month) == (14, 2)
        from audit.models import AuditLog

        assert AuditLog.objects.filter(action="money.expense_added").exists()  # same audit as typing it in
    again = owner.post(f"/api/ai/entries/{drafts['expense']['id']}/?action=approve", {}, format="json")
    assert again.status_code == 400  # never saved twice


def test_a_chosen_number_gets_a_real_sms_code_and_others_see_it_on_screen(client, settings, monkeypatch):
    from messaging import providers

    sent = []
    monkeypatch.setattr(providers.Msg91, "sms", lambda self, phone, template, variables: sent.append((phone, variables)))
    settings.OTP = {**settings.OTP, "SMS_NUMBERS": {"+919000000901"}, "DEV_ECHO": True}
    settings.MESSAGING = {**settings.MESSAGING, "MSG91_AUTH_KEY": "k", "MSG91_SMS_OTP_TEMPLATE_ID": "t1"}
    settings.DEBUG = True
    h = {"HTTP_X_APP_CSRF": "1"}
    mine = client.post("/api/auth/otp/request/", {"phone": "9000000901"}, content_type="application/json", **h).json()
    assert "dev_code" not in mine and sent and sent[0][0] == "+919000000901"
    other = client.post("/api/auth/otp/request/", {"phone": "9000010002"}, content_type="application/json", **h).json()
    assert other.get("dev_code") and len(sent) == 1


def test_a_dictated_order_goes_on_the_sell_screen(shop, api, model):  # noqa: F811
    script, calls = model
    cashier = api(shop["manager"], shop["tenant"])  # anyone who can ask Vidhura and bill
    script.append(reply([Block(type="tool_use", id="t1", name="fill_bill", input={
        "items": [{"name": "masala dosas", "qty": 2}, {"name": "Filter coffee", "qty": 1}, {"name": "pizza"}],
        "table": "2", "guests": 3})], "tool_use"))
    script.append(reply([Block(type="text", text="Two masala dosas and a filter coffee are on Table 2's bill.")], "end_turn"))
    r = cashier.post("/api/ai/ask/", {"message": "two masala dosa and one filter coffee for table 2, three people",
                                      "spoken": True, "screen": "sell"}, format="json").json()
    bill = r["bill"]
    assert [(ln["name"], ln["qty"]) for ln in bill["lines"]] == [("Masala dosa", 2), ("Filter coffee", 1)]
    assert bill["table"]["name"] == "Table 2" and bill["guests"] == 3 and r["navigate"] == "/app/sell"
    assert "read aloud" in calls[0]["system"] and "'sell' screen" in calls[0]["system"]
    tool_result = calls[1]["messages"][-1]["content"][0]["content"]
    assert "pizza" in tool_result  # not on the menu: Vidhura says so


def test_focus_mode_runs_a_bill_by_voice_with_spoken_yes(shop, api, model):  # noqa: F811
    script, calls = model
    cashier = api(shop["cashier"], shop["tenant"])
    script.append(reply([Block(type="tool_use", id="t1", name="create_bill", input={
        "items": [{"name": "Masala dosa", "qty": 2}, {"name": "Filter coffee"}], "table": "3", "guests": 2})], "tool_use"))
    script.append(reply([Block(type="text", text="Two masala dosas and a filter coffee for Table 3. Shall I?")], "end_turn"))
    r = cashier.post("/api/ai/ask/", {"message": "bill for table 3, two masala dosa and a coffee", "spoken": True},
                     format="json").json()
    action = r["actions"][0]
    assert action["kind"] == "hold_bill" and "Table 3" in action["summary"] and action["status"] == "pending"
    done = cashier.post(f"/api/ai/actions/{action['id']}/confirm/").json()  # the person said "yes"
    assert done["status"] == "done" and done["params"]["order"]
    tables = cashier.get("/api/resources/board/").json()
    t3 = next(t for f in tables["floors"] for t in f["tables"] if t["name"] == "Table 3")
    assert t3["status"] == "in_use" and t3["bill"]["total_paise"] == done["params"]["total_paise"]

    script.append(reply([Block(type="tool_use", id="t2", name="take_payment", input={"table": "3", "method": "cash"})],
                        "tool_use"))
    script.append(reply([Block(type="text", text="Take the cash?")], "end_turn"))
    pay = cashier.post("/api/ai/ask/", {"message": "they paid cash", "spoken": True}, format="json").json()["actions"][0]
    paid = cashier.post(f"/api/ai/actions/{pay['id']}/confirm/").json()
    assert paid["status"] == "done" and paid["params"]["bill_number"]

    script.append(reply([Block(type="tool_use", id="t3", name="send_bill", input={"phone": "98450 33333"})], "tool_use"))
    script.append(reply([Block(type="text", text="Send it?")], "end_turn"))
    send = cashier.post("/api/ai/ask/", {"message": "send the bill to 98450 33333"}, format="json").json()["actions"][0]
    sent = cashier.post(f"/api/ai/actions/{send['id']}/confirm/").json()
    assert sent["params"]["wa_url"].startswith("https://wa.me/919845033333")

    script.append(reply([Block(type="tool_use", id="t4", name="sales_summary", input={})], "tool_use"))
    script.append(reply([Block(type="text", text="Sales today are ₹374.")], "end_turn"))
    shown = cashier.post("/api/ai/ask/", {"message": "show me today's sales", "spoken": True}, format="json").json()
    assert shown["visuals"] and shown["visuals"][0]["type"] == "sales_summary"


def test_focus_voice_tools_run_with_the_persons_permissions_and_usage_is_metered(shop, api):  # noqa: F811
    import json

    cashier = api(shop["cashier"], shop["tenant"])
    r = cashier.post("/api/ai/realtime/tool/", {"name": "create_bill", "arguments": json.dumps(
        {"items": [{"name": "Filter coffee", "qty": 2}], "table": "1"})}, format="json").json()
    action = r["actions"][0]
    assert action["kind"] == "hold_bill" and r["output"]["status"] == "waiting_for_confirmation"
    done = cashier.post("/api/ai/realtime/tool/", {"name": "confirm_action", "arguments": json.dumps(
        {"action_id": action["id"]})}, format="json").json()
    assert done["output"]["status"] == "done" and done["actions"][0]["status"] == "done"
    sales = cashier.post("/api/ai/realtime/tool/", {"name": "sales_summary", "arguments": "{}"}, format="json").json()
    assert sales["visual"]["type"] == "sales_summary"
    owner_only = cashier.post("/api/ai/realtime/tool/", {"name": "profit_and_loss", "arguments": "{}"},
                              format="json").json()
    assert "error" in owner_only["output"]  # a cashier's voice can't reach the profit numbers
    cashier.post("/api/ai/realtime/usage/", {"model": "gpt-realtime-2.1", "usage": {
        "input_token_details": {"audio_tokens": 400, "text_tokens": 900}, "output_token_details": {"audio_tokens": 300}}},
        format="json")
    from core.context import tenant_context
    from metering.models import CostEvent

    with tenant_context(shop["tenant"].id):
        ev = CostEvent.objects.get(feature="ai.realtime")
        assert ev.quantities["audio_output_tokens"] == 300 and ev.cost_inr_paise > 0
