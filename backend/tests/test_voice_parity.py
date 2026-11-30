"""Voice parity: every change a screen can make, Vidhura can make by voice through the same API call, unless it is
listed below with a real reason. A new write endpoint that is neither fails this test, so parity can't slip quietly.

Run with -s to see the matrix: module → operation → voice, or not by voice and why.

Also here: saying yes twice (two confirms of one action, or "approve it" again) never makes two bills or payments."""

from collections import defaultdict

import pytest

from ai import operations
from core.context import tenant_context

from .test_sales import shop  # noqa: F401
from .test_voice_operations import tool

pytestmark = pytest.mark.django_db

WRITES = ("post", "put", "patch", "delete")

SIGN_IN = "credentials: signing in, OTP, PIN login and session tokens are never spoken"
GUEST = "a public guest page (no sign-in): the customer's own action on their phone"
UPLOAD = "a file upload: needs a camera or a file"
DEVICE = "a device token is a credential issued to a till or a screen"
UPI_QR = ("the UPI QR has to be on a screen to be scanned: Focus drives it with its own collect_upi, cancel_upi_qr and "
          "mark_upi_paid_test tools")
WHATSAPP = "linking WhatsApp needs its QR scanned with the phone"
CHAT = "Vidhura's own chat plumbing (the conversation itself, not a business change)"
VOICE = "Vidhura's own voice and realtime plumbing"
CONFIRM = "the yes/no on Vidhura's own pending action: voice has confirm_action and cancel_action"
DRAFTS = "Vidhura's own drafts: voice saves or drops them with prepare_records and answer_drafts"
PROPOSALS = "Vidhura's own proposals: voice applies them with apply_proposal"


def put_twin(patch_id: str) -> str:
    return f"the PUT twin of {patch_id}, which voice uses for the same change"


NOT_BY_VOICE = {
    # Credentials and sessions
    "auth_otp_request_create": SIGN_IN, "auth_otp_verify_create": SIGN_IN, "auth_pin_login_create": SIGN_IN,
    "auth_pin_roster_create": SIGN_IN, "auth_refresh_create": SIGN_IN, "auth_logout_create": SIGN_IN,
    "me_partial_update": "the person's own profile, changed only by them on their own screen",
    "members_pin_create": "a PIN is a credential: set only by its owner, typed on the screen",
    "devices_create": DEVICE, "devices_deactivate_create": DEVICE,
    "businesses_create": "making a new business happens at sign-up, outside any business",
    # Guest pages
    "public_feedback_post": GUEST, "public_feedback_google": GUEST, "public_menu_create": GUEST,
    "public_unsubscribe_create": GUEST, "public_click_create": GUEST,
    # Screens and QR codes
    "display_create": "the customer-facing screen's own feed, pushed by the till as the cart changes",
    "payments_upi_create": UPI_QR, "payments_upi_cancel_create": UPI_QR, "payments_upi_simulate_create": UPI_QR,
    "whatsapp_create": WHATSAPP, "whatsapp_logout_create": WHATSAPP,
    # Files
    "ads_items_image_create": UPLOAD, "catalog_import_read_create": UPLOAD,
    "catalog_item_extras_photo_create": UPLOAD, "cctv_cameras_check_create": UPLOAD + " (a camera frame)",
    "cctv_cameras_video_create": UPLOAD + " (a test video for a camera)",
    "inventory_purchases_attach_create": UPLOAD, "inventory_purchases_read_invoice_create": UPLOAD,
    "licences_document_create": UPLOAD, "marketing_influencers_read_insights_create": UPLOAD,
    "money_bills_read_create": UPLOAD, "money_expenses_receipt_create": UPLOAD,
    "money_expenses_read_receipt_create": UPLOAD, "tasks_photo_create": UPLOAD + " (proof photo)",
    # The same change, by PATCH
    "catalog_addon_groups_update": put_twin("catalog_addon_groups_partial_update"),
    "catalog_categories_update": put_twin("catalog_categories_partial_update"),
    "catalog_items_update": put_twin("catalog_items_partial_update"),
    "cctv_cameras_update": put_twin("cctv_cameras_partial_update"),
    "checklists_update": put_twin("checklists_partial_update"),
    "customers_update": put_twin("customers_partial_update"),
    "floors_update": put_twin("floors_partial_update"),
    "inventory_items_update": put_twin("inventory_items_partial_update"),
    "inventory_suppliers_update": put_twin("inventory_suppliers_partial_update"),
    "locations_update": put_twin("locations_partial_update"),
    "marketing_influencers_update": put_twin("marketing_influencers_partial_update"),
    "marketing_offers_update": put_twin("marketing_offers_partial_update"),
    "marketing_posts_update": put_twin("marketing_posts_partial_update"),
    "money_categories_update": put_twin("money_categories_partial_update"),
    "money_recurring_update": put_twin("money_recurring_partial_update"),
    "people_shifts_update": put_twin("people_shifts_partial_update"),
    "resources_update": put_twin("resources_partial_update"),
    "vision_cameras_update": put_twin("vision_cameras_partial_update"),
    # Vidhura's own plumbing
    "ai_ask_create": CHAT, "ai_conversations_create": CHAT, "ai_conversations_partial_update": CHAT,
    "ai_conversations_destroy": CHAT, "ai_conversations_messages_create": CHAT,
    "ai_conversations_messages_audio_create": VOICE, "ai_voice_speak_create": VOICE,
    "ai_voice_transcribe_create": VOICE, "ai_realtime_session_create": VOICE, "ai_realtime_tool_create": VOICE,
    "ai_realtime_usage_create": VOICE, "ai_realtime_onboarding_session_create": VOICE,
    "ai_realtime_onboarding_usage_create": VOICE,
    "ai_actions_confirm_create": CONFIRM, "ai_actions_cancel_create": CONFIRM,
    "ai_entries_create": DRAFTS, "ai_entries_partial_update": DRAFTS, "ai_entries_approve_all_create": DRAFTS,
    "ai_entries_read_create": DRAFTS,
    "ai_proposals_apply_create": PROPOSALS, "ai_proposals_dismiss_create": PROPOSALS,
    "ai_proposals_undo_create": PROPOSALS, "ai_proposals_refresh_create": PROPOSALS,
}


def _write_operations() -> dict[str, tuple[str, str]]:
    """Every write in the API schema: operation id -> (METHOD, path)."""
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    out = {}
    for path, item in schema["paths"].items():
        for method, spec in item.items():
            if method in WRITES:
                out[spec["operationId"]] = (method.upper(), path)
    return out


def _module(path: str) -> str:
    segs = operations._segments(path)
    return operations.MODULES.get(segs[0], segs[0]) if segs else "app"


def test_every_write_is_by_voice_or_has_a_reason_not_to_be():
    writes = _write_operations()
    reg = operations.registry()
    by_voice = {op_id for op_id in writes if op_id in reg}
    neither = sorted(op_id for op_id in writes if op_id not in reg and op_id not in NOT_BY_VOICE)
    assert not neither, ("New write endpoints that voice can't reach and that have no reason in NOT_BY_VOICE "
                         f"(wire them into ai.operations, or say why not): {neither}")
    both = sorted(set(NOT_BY_VOICE) & by_voice)
    assert not both, f"Reachable by voice now, so take them out of NOT_BY_VOICE: {both}"
    stale = sorted(set(NOT_BY_VOICE) - set(writes))
    assert not stale, f"No longer in the API, so take them out of NOT_BY_VOICE: {stale}"
    for op_id, why in NOT_BY_VOICE.items():
        assert len(why) > 20, op_id
        if why.startswith("the PUT twin of "):
            twin = why.split()[4].rstrip(",")
            assert twin in reg and reg[twin].method == "PATCH", f"{op_id}: its PATCH twin {twin} isn't by voice"

    rows = defaultdict(list)
    for op_id, (method, path) in writes.items():
        op = reg.get(op_id)
        rows[op.module if op else _module(path)].append(
            (op_id, method, "voice" if op else "not by voice", op.title if op else NOT_BY_VOICE[op_id]))
    print(f"\n\nVOICE PARITY: {len(writes)} writes, {len(by_voice)} by voice, {len(writes) - len(by_voice)} not "
          "by voice\n")
    for module in sorted(rows):
        voiced = sum(1 for r in rows[module] if r[2] == "voice")
        print(f"{module}  ({voiced} of {len(rows[module])} by voice)")
        for op_id, method, how, note in sorted(rows[module], key=lambda r: (r[2] != "voice", r[0])):
            print(f"    {method:6} {op_id:48} {how:13} {note}")
    print()


def test_every_operation_says_what_it_does():
    """Search and the confirmation card need a real title or summary, not just 'Add a record'."""
    vague = sorted(op.id for op in operations.registry().values()
                   if op.id not in operations.CURATED and (not op.about or op.about.lower() == op.title.lower()))
    assert not vague, f"Give these a docstring or a curated title in ai.operations: {vague}"


def test_the_billing_operations_are_by_voice():
    reg = operations.registry()
    for op_id, method in (("orders_amount_create", "POST"), ("orders_partial_update", "PATCH"),
                          ("orders_pay_create", "POST"), ("orders_void_create", "POST"),
                          ("orders_open_list", "GET"), ("orders_details_retrieve", "GET"),
                          ("sales_transactions_list", "GET")):
        assert reg[op_id].method == method and reg[op_id].module == "sales" and reg[op_id].about, op_id
    amount = {f.name: f for f in reg["orders_amount_create"].fields}
    assert amount["amount_paise"].required and amount["location"].required  # Focus fills the outlet itself
    assert amount["gst"].enum == ("add", "included", "none") and not amount["buyer_gstin"].required
    assert {"amount_paise", "gst", "tax_bp", "change", "add", "buyer_name", "buyer_gstin"} <= {
        f.name for f in reg["orders_partial_update"].fields}
    assert reg["orders_details_retrieve"].params == ("id",)


# ---- saying yes twice -------------------------------------------------------------------------------------------------


def _counts(tenant):
    from sales.models import Order, Payment

    with tenant_context(tenant.id):
        return Order.objects.exclude(status="void").count(), Payment.objects.count()


def _again(action_id, tenant, owner_user):
    """A second confirm that read the action as still pending (two taps, or the voice and a tap at once): it runs the
    same API call again, with the same idempotency key."""
    from ai.models import PendingAction
    from tenancy.models import Membership

    with tenant_context(tenant.id):
        action = PendingAction.objects.get(id=action_id)
        action.status = PendingAction.Status.PENDING
        action.save(update_fields=["status"])
        operations.confirm(action, Membership.objects.get(user=owner_user))


def test_confirming_an_amount_bill_twice_makes_one_bill_and_one_payment(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    made = tool(owner, "prepare_operation", operation_id="orders_amount_create", summary="Bill ABC Company ₹5,000",
                body={"amount_rupees": 5000, "buyer_name": "ABC Company"})
    action_id = made["actions"][0]["id"]
    assert tool(owner, "confirm_action", action_id=action_id)["output"]["status"] == "done"
    assert "already decided" in tool(owner, "confirm_action", action_id=action_id)["output"]["error"]
    assert owner.post(f"/api/ai/actions/{action_id}/confirm/").status_code == 400  # a tap after the spoken yes
    _again(action_id, shop["tenant"], shop["owner"])  # even a racing second confirm replays, never repeats
    assert _counts(shop["tenant"]) == (1, 0)

    bill_id = tool(owner, "read", operation_id="orders_open_list")["output"]["rows"][0]["id"]
    pay = tool(owner, "prepare_operation", operation_id="orders_pay_create", path_params={"id": bill_id},
               body={"method": "cash"}, summary="Take ₹5,000 in cash")
    pay_id = pay["actions"][0]["id"]
    assert tool(owner, "confirm_action", action_id=pay_id)["output"]["status"] == "done"   # "approve it"
    assert "error" in tool(owner, "confirm_action", action_id=pay_id)["output"]             # "approve it" again
    _again(pay_id, shop["tenant"], shop["owner"])
    # "Approve it" heard as a fresh request: prepared again, and refused on the yes, because it is paid.
    repeat = tool(owner, "prepare_operation", operation_id="orders_pay_create", path_params={"id": bill_id},
                  body={"method": "cash"}, summary="Take ₹5,000 in cash")
    refused = tool(owner, "confirm_action", action_id=repeat["actions"][0]["id"])["output"]
    assert "already paid" in refused["error"]
    assert _counts(shop["tenant"]) == (1, 1)


def test_a_double_tap_on_pay_or_change_does_it_once(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    order = owner.post("/api/orders/amount/", {"location": str(shop["location"].id), "amount_paise": 100000},
                       format="json").json()["order"]
    key = {"HTTP_IDEMPOTENCY_KEY": "tap-1"}
    first = owner.patch(f"/api/orders/{order['id']}/", {"amount_paise": 150000}, format="json", **key)
    second = owner.patch(f"/api/orders/{order['id']}/", {"amount_paise": 150000}, format="json", **key)
    assert first.status_code == second.status_code == 200 and second["Idempotent-Replay"] == "true"
    pay = {"HTTP_IDEMPOTENCY_KEY": "tap-2"}
    one = owner.post(f"/api/orders/{order['id']}/pay/", {"method": "upi"}, format="json", **pay)
    two = owner.post(f"/api/orders/{order['id']}/pay/", {"method": "upi"}, format="json", **pay)
    assert one.status_code == two.status_code == 200 and two["Idempotent-Replay"] == "true"
    assert one.json()["order"]["bill_number"] == two.json()["order"]["bill_number"]
    assert owner.post(f"/api/orders/{order['id']}/pay/", {"method": "upi"}, format="json").status_code == 400
    assert _counts(shop["tenant"]) == (1, 1)


def test_a_spoken_bill_confirmed_twice_is_one_bill(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    made = tool(owner, "create_bill", items=[{"name": "Masala dosa", "qty": 2}])
    action_id = made["actions"][0]["id"]
    assert tool(owner, "confirm_action", action_id=action_id)["output"]["status"] == "done"
    assert "already decided" in tool(owner, "confirm_action", action_id=action_id)["output"]["error"]
    paid = tool(owner, "take_payment", method="cash")
    assert tool(owner, "confirm_action", action_id=paid["actions"][0]["id"])["output"]["status"] == "done"
    assert "error" in tool(owner, "take_payment", method="cash")["output"]  # nothing open is left to pay
    assert _counts(shop["tenant"]) == (1, 1)
