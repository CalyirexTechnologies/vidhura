"""Every operation by voice: find it, read names to ids, prepare it, and it happens only on a yes, through the app's
own API as the person who said yes (their permission, the view's validation and audit)."""

import json
from types import SimpleNamespace

import pytest

from ai import operations
from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def tool(client, name, **args):
    r = client.post("/api/ai/realtime/tool/", {"name": name, "arguments": json.dumps(args)}, format="json")
    assert r.status_code == 200, r.content
    return r.json()


def test_the_registry_builds_from_the_api_and_leaves_out_what_voice_must_not_touch():
    reg = operations.registry()
    assert len(reg) > 150 and sum(op.writes for op in reg.values()) > 100
    assert operations.registry() is reg  # built once, kept in the process
    paths = [op.path for op in reg.values()]
    for prefix in ("/api/auth/", "/api/public/", "/api/ai/", "/api/devices/", "/api/session/", "/api/me/",
                   "/api/businesses/", "/api/payments/upi/"):
        assert not any(p.startswith(prefix) for p in paths), prefix
    for op_id in ("members_pin_create", "money_expenses_receipt_create", "tasks_photo_create",
                  "catalog_import_read_create", "money_expenses_export_retrieve", "whatsapp_create",
                  "whatsapp_logout_create", "catalog_items_update"):
        assert op_id not in reg, op_id
    why = {e[0]: e[3] for e in operations.excluded()}
    assert "file upload" in why["tasks_photo_create"] and why["auth_otp_request_create"] == "signing in"
    assert why["catalog_items_update"].startswith("the PATCH form")  # the change itself stays reachable
    op = reg["customers_collect_create"]
    assert op.method == "POST" and op.params == ("id",) and op.module == "customers" and op.money
    assert {f.name for f in op.fields} >= {"amount_paise", "method"} and op.perm
    assert next(f for f in op.fields if f.name == "method").enum == ("cash", "upi", "card")
    assert reg["customers_list"].method == "GET" and "q" in {q.name for q in reg["customers_list"].query}


def test_messages_and_money_are_flagged():
    reg = operations.registry()
    assert reg["orders_send_bill_create"].sends == "whatsapp" and reg["orders_email_bill_create"].sends == "email"
    assert reg["marketing_campaigns_send_create"].sends and reg["members_create"].sends == "sms"
    assert reg["home_digest_create"].sends and reg["whatsapp_test_create"].sends
    assert not reg["customers_create"].sends and not reg["tasks_create"].sends
    for op_id in ("orders_refund_create", "inventory_suppliers_pay_create", "credits_buy_create",
                  "people_payroll_create", "customers_collect_create"):
        assert reg[op_id].money, op_id
    assert not reg["money_expenses_create"].money
    described = operations.describe(reg["orders_send_bill_create"])
    assert described["sends_messages"] == "whatsapp" and described["path_params"]["id"].endswith("orders_list")


@pytest.mark.parametrize("said, best", [
    ("clock in Ravi", "people_clock_create"),
    ("add a customer", "customers_create"),
    ("record an expense", "money_expenses_create"),
    ("mark table 3 ready", "resources_transition_create"),
    ("approve leave", "people_leave_approve_create"),
    ("new supplier purchase", "inventory_purchases_create"),
    ("change masala dosa price", "catalog_items_partial_update"),
    ("create an offer", "marketing_offers_create"),
    ("void a bill", "orders_void_create"),
    ("add a task", "tasks_create"),
    ("collect udhaar from Suresh", "customers_collect_create"),
    ("KOT is ready", "kitchen_tickets_advance_create"),
    ("who is on leave", "people_leave_list"),
    ("add a shift for Meena tomorrow", "people_shifts_create"),
])
def test_find_operations_ranks_what_was_meant_first(said, best):
    assert operations.search(said, None, 3)[0][1].id == best


def test_reading_is_get_only_trimmed_and_finds_names(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    for n in range(11):
        owner.post("/api/customers/", {"phone": f"+9198450{n:05d}", "name": f"Guest {n}", "notes": "x" * 300},
                   format="json")
    out = tool(owner, "read", operation_id="customers_list")["output"]
    assert len(out["rows"]) == 8 and out["found"] == 11 and "note" in out
    row = out["rows"][0]
    assert row["id"] and row["name"].startswith("Guest") and len(row["notes"]) <= 80
    assert not any(k.endswith("_paise") for k in row)
    found = tool(owner, "read", operation_id="catalog_items_list", match="masala dosa")["output"]
    assert [r["name"] for r in found["rows"]] == ["Masala dosa"] and found["rows"][0]["price_rupees"] > 0
    assert not any(k in found["rows"][0] for k in ("photo", "photo_url", "image"))
    refused = tool(owner, "read", operation_id="customers_create", body={"phone": "+919845011111"})["output"]
    assert "prepare_operation" in refused["error"]
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer

        assert not Customer.objects.filter(phone="+919845011111").exists()  # a read never writes


def test_prepare_then_yes_runs_the_real_view_as_the_person(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    found = tool(owner, "find_operations", query="add a customer")["output"]
    assert found["operations"][0]["operation_id"] == "customers_create"
    assert "credit_limit_rupees" in found["operations"][0]["inputs"]
    r = tool(owner, "prepare_operation", operation_id="customers_create", summary="Add Anita as a customer",
             body={"phone": "+919845022222", "name": "Anita", "credit_limit_rupees": 500})
    out, action = r["output"], r["actions"][0]
    assert out["status"] == "waiting_for_confirmation"  # an input the app won't take is refused: test_voice_gaps
    assert action["kind"] == "api_operation" and action["status"] == "pending"
    rows = {row["label"]: row["value"] for row in action["params"]["rows"]}
    assert rows["Phone"] == "+919845022222" and rows["Udhaar limit"] == "₹500"
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer

        assert not Customer.objects.filter(phone="+919845022222").exists()  # nothing until the yes
    done = tool(owner, "confirm_action", action_id=action["id"])
    assert done["output"]["status"] == "done" and done["actions"][0]["status"] == "done"
    assert "Anita" in done["output"]["result"]
    with tenant_context(shop["tenant"].id):
        from audit.models import AuditLog

        anita = Customer.objects.get(phone="+919845022222")
        assert anita.credit_limit_paise == 50000
        log = AuditLog.objects.filter(action="customer.created", entity_id=str(anita.id)).get()
        assert log.actor_user_id == shop["owner"].id  # the view's own audit, as the person

    # A change by id: read the item by name, prepare the new price, and a tapped Yes confirms it.
    dosa = tool(owner, "read", operation_id="catalog_items_list", match="masala dosa")["output"]["rows"][0]
    r = tool(owner, "prepare_operation", operation_id="catalog_items_partial_update", path_params={"id": dosa["id"]},
             body={"price_rupees": 125}, summary="Masala dosa to ₹125")
    rows = {row["label"]: row["value"] for row in r["actions"][0]["params"]["rows"]}
    assert rows["Item"] == "Masala dosa" and rows["Price"] == "₹125"
    tapped = owner.post(f"/api/ai/actions/{r['actions'][0]['id']}/confirm/")
    assert tapped.status_code == 200 and tapped.json()["status"] == "done", tapped.json()
    with tenant_context(shop["tenant"].id):
        shop["items"]["Masala dosa"].refresh_from_db()
        assert shop["items"]["Masala dosa"].price_paise == 12500


def test_a_cashier_cannot_run_a_manager_only_operation(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    found = tool(cashier, "find_operations", query="change masala dosa price")["output"]
    assert "catalog_items_partial_update" not in [o["operation_id"] for o in found["operations"]]
    assert "can't" in found["not_allowed"]
    dosa_id, before = str(shop["items"]["Masala dosa"].id), shop["items"]["Masala dosa"].price_paise
    refused = tool(cashier, "prepare_operation", operation_id="catalog_items_partial_update",
                   path_params={"id": dosa_id}, body={"price_rupees": 1}, summary="Dosa for ₹1")["output"]
    assert "role can't" in refused["error"]
    # Even an action the owner prepared does nothing when a cashier says yes: the view checks the confirmer.
    prepared = tool(owner, "prepare_operation", operation_id="catalog_items_partial_update",
                    path_params={"id": dosa_id}, body={"price_rupees": 1}, summary="Dosa for ₹1")
    r = cashier.post(f"/api/ai/actions/{prepared['actions'][0]['id']}/confirm/")
    assert r.status_code == 400 and "not allow" in r.json()["detail"]
    with tenant_context(shop["tenant"].id):
        shop["items"]["Masala dosa"].refresh_from_db()
        assert shop["items"]["Masala dosa"].price_paise == before


def test_validation_errors_come_back_in_words(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    missing = tool(owner, "prepare_operation", operation_id="customers_create", body={"name": "No phone"},
                   summary="Add a customer")["output"]
    assert "missing phone" in missing["error"] and missing["note"]
    wrong = tool(owner, "prepare_operation", operation_id="money_expenses_create", summary="Expense",
                 body={"kind": "weird", "amount_rupees": "lots", "spent_on": "today"})["output"]
    assert "kind must be one of bill, claim, petty" in wrong["error"] and "amount_rupees" in wrong["error"]
    assert "missing category" in wrong["error"]
    bad_id = tool(owner, "prepare_operation", operation_id="orders_void_create", path_params={"id": "bill 12"},
                  body={"reason": "x"}, summary="Void bill 12")["output"]
    assert "orders_list" in bad_id["error"]
    # The view's own validation, after the yes: said in words, and nothing saved.
    r = tool(owner, "prepare_operation", operation_id="customers_create", body={"phone": "12", "name": "Short"},
             summary="Add Short")
    failed = tool(owner, "confirm_action", action_id=r["actions"][0]["id"])
    assert failed["output"]["error"].startswith("phone:") and failed["actions"][0]["status"] == "failed"
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer

        assert not Customer.objects.filter(name="Short").exists()


def test_an_operation_that_sends_a_message_names_who_gets_it(shop, api):  # noqa: F811
    from .test_sales import bill, line

    owner = api(shop["owner"], shop["tenant"])
    paid = bill(owner, shop, [line(shop, "Filter coffee")],
                payments=[{"method": "cash", "amount_paise": 4000}]).json()["order"]
    found = tool(owner, "find_operations", query="send the bill on whatsapp")["output"]["operations"]
    assert found[0]["operation_id"] == "orders_send_bill_create" and found[0]["sends_messages"] == "whatsapp"
    asked = tool(owner, "prepare_operation", operation_id="orders_send_bill_create", path_params={"id": paid["id"]},
                 summary="Send the bill")["output"]
    assert "missing to" in asked["error"]  # a message never goes without saying to whom
    r = tool(owner, "prepare_operation", operation_id="orders_send_bill_create", path_params={"id": paid["id"]},
             body={"phone": "+919845033333"}, summary=f"Send bill {paid['bill_number']} on WhatsApp")
    assert r["output"]["sends_messages"] == "message" and r["output"]["recipients"] == "+919845033333"
    params = r["actions"][0]["params"]
    # The old send goes the tracked way: the customer's message log and WhatsApp's own status.
    assert params["operation_id"] == "messages_send_bill_create" and params["recipients"] == "+919845033333"
    assert params["body"] == {"order": paid["id"], "channel": "whatsapp", "to": "+919845033333"}
    tool(owner, "cancel_action", action_id=r["actions"][0]["id"])  # never sent in a test


def test_a_counter_pin_session_reaches_only_front_line_operations(shop):  # noqa: F811
    with tenant_context(shop["tenant"].id):
        from tenancy.models import Membership

        member = Membership.objects.select_related("role", "user").get(user=shop["owner"])
        perms = operations._perms(member)
        everything = {op.id for _, op in operations.search("add a supplier", perms, 50)}
        pin = SimpleNamespace(user=shop["owner"], auth=None, session_scope="pin")
        with operations.acting_as(pin):
            front = {op.id for _, op in operations.search("add a supplier", perms, 50)}
            assert "inventory_suppliers_create" in everything and "inventory_suppliers_create" not in front
            assert "customers_create" in {op.id for _, op in operations.search("add a customer", perms, 50)}
            assert "error" in operations.prepare({"operation_id": "inventory_suppliers_create", "summary": "x",
                                                  "body": {"name": "Metro"}}, member, [])


def test_voice_and_typed_ask_both_get_the_operation_tools(shop):  # noqa: F811
    from ai import action_tools, realtime

    names = {t["name"] for t in realtime.tool_specs()}
    assert {"find_operations", "read", "prepare_operation", "confirm_action"} <= names
    assert {"find_operations", "read", "prepare_operation"} <= action_tools.NAMES  # the typed Ask agent's tools
    with tenant_context(shop["tenant"].id):
        assert "find_operations" in realtime.instructions(shop["tenant"], "en")


def test_when_drafts_cant_be_read_the_voice_is_pointed_to_operations(shop, api, monkeypatch):  # noqa: F811
    from ai import entry
    from ai.llm import AIUnavailable

    def down(**kwargs):
        raise AIUnavailable("model down")

    monkeypatch.setattr(entry, "read", down)
    owner = api(shop["owner"], shop["tenant"])
    out = tool(owner, "prepare_records", what="Paid 250 to the plumber")["output"]
    assert "prepare_operation" in out["error"]  # a friendly way on, not a server error
