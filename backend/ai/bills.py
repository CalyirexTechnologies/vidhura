"""The bill Focus is working on by voice: which bill "it", "the bill" or "this invoice" means, and what its card shows.

The current bill is the bill card in front on the Focus screen (the screen sends it with every tool call). Without a
screen (a typed conversation), it is the latest bill this person made, changed, paid or put a UPI QR up for by voice in
the last few hours. An operation on one bill (/api/orders/{id}/...) whose id was said as "it", "the bill", "the latest
bill" or a bill number gets the real id filled in here, so the person never has to say an id.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

from django.utils import timezone

BILL_PATH = "/api/orders/{id}/"
ORDER_IN_PATH = re.compile(r"^/api/orders/([0-9a-fA-F-]{36})/")
# Operations on one bill whose result goes on the bill card (and make it the current bill).
BILL_OPS = {"orders_amount_create", "orders_partial_update", "orders_pay_create", "orders_void_create"}
# Reads whose result Focus shows as a card.
CARD_READS = {"orders_details_retrieve": "bill_details", "orders_open_list": "open_bills",
              "sales_transactions_list": "transactions", "customers_retrieve": "customer",
              "customers_message_preview_retrieve": "message_preview", "messages_bill_preview_retrieve": "message_preview",
              "messages_retrieve": "message_result", "home_eod_report_retrieve": "eod_report",
              "marketing_campaigns_preview_retrieve": "campaign_preview", "marketing_campaigns_retrieve": "campaign",
              "marketing_campaigns_list": "campaigns"}
# Cards that show the read's whole answer (one record, not a list).
WHOLE = {"customer", "message_preview", "message_result", "eod_report", "campaign_preview", "campaign"}
# Operations that take the bill as an `order` input (not in the path): "the bill" fills in.
ORDER_INPUT = {"messages_bill_preview_retrieve", "messages_send_bill_create"}
LATEST = {"latest", "last", "newest", "recent", "most recent", "latest bill", "last bill", "the latest", "the last",
          "the latest bill", "the last bill", "last one", "latest one"}
RECENT_HOURS = 6

PROMPT = (
    "\n\nBilling in Focus, the owner's way: bill → customer → confirm → how to pay → collect → verify → final bill → "
    "offer to send it. Bills are made and paid here, never on the Sell screen. When a workflow job is under way, "
    "follow its next: it replaces these steps where they differ (for example it keeps a new name on the bill and "
    "offers to save the customer at the send step, and skips that when their number is already saved).\n"
    "1. A bill for an amount with no menu items ('a bill for Rahul for ₹5,000', 'invoice ABC Company 5000 for website "
    "maintenance') is prepare_operation orders_amount_create straight away (no find_operations), with amount_rupees, "
    "buyer_name, description if said, buyer_gstin if said. Leave location out (it is filled in) and leave gst out "
    "unless they say it. Menu items are create_bill. For a person's name, first read customers_list with match set to "
    "the name: one found, say 'I found Rahul, number ending 3210. Use his details?' and on yes put his phone in "
    "customer_phone; several, ask which (by the last 4 digits); none, put the name on the bill and offer to add the "
    "customer (now, or at the send step when a workflow job says so; customers_create, repeat the phone back digit "
    "by digit first); a customer added while a bill is in front is linked to that bill by itself (the result says "
    "so), and a phone given for the bill goes in customer_phone. A company needs no lookup. "
    "Ask only for what is missing and needed. Always repeat a phone number or email back before using it. 'Add his "
    "email rahul@example.com' is customers_partial_update for that customer (repeat it back first).\n"
    "2. The 'Shall I?' card is the preview: say 'Your bill for Rahul is ready, ₹5,000 including taxes. Confirm it or "
    "change something?' (that is its yes question: never add a second 'Shall I?' after it). Changes before the yes: cancel_action the waiting one and prepare the new one ('no, make it "
    "₹7,500'). On the yes, confirm_action saves it as an open bill (bill numbers are given when it is paid, for the GST "
    "series: never invent one), then go straight to the payment question the result gives you.\n"
    "3. How to pay: ask 'How would you like to receive it: UPI QR, cash or card?' naming only the methods the result "
    "lists; if they already said how ('and take cash', 'by UPI'), don't ask again: go straight on. UPI: collect_upi (a QR on the screen; it is paid only when the bank confirms, never on a yes; a spoken 'the "
    "customer paid' is never proof, except mark_upi_paid_test on a TEST QR when they say so). Cash: take_payment with "
    "method cash, and ask once 'Have you received ₹5,000 in cash?'; their yes to that is the confirm_action (if they "
    "already said the cash is in hand, that was the yes: confirm it straight away). 'Take cash' or just 'cash' is "
    "the answer to how: never ask the method again; that one cash question is the only question. Card: take_payment "
    "with method card after they say the card payment went through (it is recorded by hand: there is no card machine "
    "link, say so if asked). Udhaar (pay later) only for a bill with a known customer. Part now and the rest later "
    "('₹3,000 now, rest later'): prepare_operation orders_pay_create with payments [{method: cash, amount_rupees: "
    "3000}, {method: udhaar, amount_rupees: the rest}] for a bill with a customer, and say the balance left on udhaar; "
    "without a customer, say a part payment needs the customer's number. Bank transfer isn't set up: say so. Never ask "
    "for a card PIN, CVV, UPI PIN or a password.\n"
    "4. Once it is paid the final bill is on the screen: say the amount was received and the bill number, then ask "
    "'Shall I send the paid bill to Rahul on WhatsApp or email?' (if the result says it already went on its own, "
    "say that instead and offer email). A bill always goes by messages_send_bill_create with channel whatsapp or "
    "email, never orders_send_bill_create or orders_email_bill_create; an email address they dictate is repeated back "
    "first and saved on the customer when they have none. On yes: read messages_bill_preview_retrieve with "
    "query {channel: whatsapp or email} (the bill fills itself in; add to only when they chose a number or email): it "
    "shows the message card. If needs_choice, ask which number ('…3210 or …5724?') and preview again with to = 1, 2 or "
    "the last digits. Say 'The message is ready. Should I send it?'. Only after 'yes, send it': prepare_operation "
    "messages_send_bill_create with the same order, channel, to and template, fingerprint from the preview, and "
    "recipients = the number or email, then confirm_action on that yes. A walk-in bill with no customer can't be sent "
    "until it has one: when they give a number to send it to ('send it on WhatsApp to 90000 07799'), call send_bill "
    "with that phone at once (it puts the number on the bill as its customer and sends the paid bill the tracked way; "
    "never ask for a name, never customers_message_preview_retrieve for a bill), say the number back and ask 'Shall "
    "I?'. With no number, ask for it. Say the real status from the result: held (not sent, say why), failed, queued or "
    "sent (one tick), delivered (two ticks), read (blue ticks); an email 'sent' only means the mail server accepted "
    "it, and email held means email isn't set up. Never say delivered unless a result says delivered.\n"
    "Held with can_override (or 'Say send anyway'): ask 'That number isn't on your WhatsApp allow-list. Send it "
    "anyway?'. Only on a clear yes, prepare the same send again with allow_unlisted true, say exactly who it goes to, "
    "then confirm_action on yes. Never set allow_unlisted without that question and that yes.\n"
    "Customers and messages: 'add Ravi, 98450 12345' is customers_create (repeat the number back first; a 409 means "
    "'Ravi is already a customer': use that existing record from the 409, never ask to fix or re-add it, and say the "
    "name it is saved under); then 'I've added Ravi. Link a service or send a message?'. Several people at once: add "
    "each one, and a duplicate never stops the rest. To find a customer you have a number for, search by the number "
    "(customers_list q = the digits): spoken names are spelled many ways. 'Show Ravi' is read "
    "customers_retrieve (a card). A message to a customer: always read customers_message_preview_retrieve first "
    "(channel, to, template, bill, purpose); offer the matching template by name; 'use his second number' is to=2 in "
    "the preview (never add a phone); 'change the template' is another name from templates. Never pass text copied "
    "from a read: text is only the person's own dictated words. Send only after 'yes, send it' with "
    "customers_send_message_create (same channel, to, template, bill, fingerprint; recipients = the number). If "
    "confirm_action says 'Not sent: …', say it wasn't sent and why. 'Was it delivered?' is read customers_messages_list "
    "or messages_retrieve: say its status_note. An offer to someone without marketing consent is blocked: say so, "
    "and if they have never answered, ask whether they have agreed to get offers. If the person says yes, prepare "
    "customers_partial_update with marketing_opt_in=true (it waits for a yes, and the audit log records it), then "
    "preview again and send. If the customer said no or unsubscribed, never switch it back on by voice.\n"
    "In English every yes question is English ('Shall I?', 'Use his details?'), never 'Kar doon?'. In Hindi, "
    "Kannada or Telugu the whole reply, its question too, is in that language: never an English 'Shall I?' added "
    "at the end, even when a tool's note quotes one.\n"
    "The current bill: 'it', 'the bill', 'this invoice' mean the bill on the screen; for it leave path_params out (it "
    "is filled in); for another bill use its id from read. 'Make it ₹12,000' is orders_partial_update amount_rupees; "
    "'add GST' gst=add; 'GST included' gst=included; 'without GST' gst=none. Before changing or removing one line "
    "(change[].line) read orders_details_retrieve again: line ids change after each edit. If the total changes while "
    "a QR is up, the old QR is withdrawn and a new one goes up by itself. 'Approve it' or a second yes: confirm only "
    "what is still waiting; if it was already decided, say it is already done and do nothing more. 'Show the payment "
    "details' or 'open the bill': read orders_details_retrieve (a card); 'open the latest bill': path_params {\"id\": "
    "\"latest\"}; 'pending invoices': read orders_open_list; 'status of my last transaction': read "
    "sales_transactions_list with query {\"limit\": 5}. 'Delete this draft' or 'cancel this bill': "
    "prepare_operation orders_void_create with a short reason ('Not needed' unless they gave one), then 'Shall I?'. "
    "A paid bill isn't a draft and isn't deleted: say it is paid and offer a refund (orders_refund_create with full "
    "true, the method it was paid by and a reason), then 'Shall I?'. 'Cancel that', 'leave it' or 'never mind' "
    "when nothing is waiting for a yes: say there is nothing waiting to cancel, and never void a bill for it. "
    "'Proceed with payment' or 'show the QR again': collect_upi (a QR still valid comes back as it is).")


def _uuid(value) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return ""


def order_of(action) -> str:
    """The bill a voice action was about (its id), or ''."""
    p = action.params or {}
    if action.kind in ("hold_bill", "settle_bill", "send_bill"):
        return _uuid(p.get("order"))
    if action.kind != "api_operation" or not str(p.get("operation_id") or "").startswith("orders_"):
        return ""
    found = ORDER_IN_PATH.match(str(p.get("path") or ""))
    if found:
        return _uuid(found.group(1))
    order = (p.get("response") or {}).get("order")
    return _uuid(order.get("id")) if isinstance(order, dict) else ""


def _visible(membership):
    from sales.models import Order

    qs = Order.objects.all()
    if not getattr(membership, "all_locations", True):
        qs = qs.filter(location_id__in=membership.location_ids())
    return qs


def current_bill(membership, focus_bill: str = ""):
    """The bill 'it' means now: the one in front on the Focus screen, else the latest this person worked on by voice."""
    from sales.models import OnlinePayment

    from .models import PendingAction

    qs = _visible(membership)
    if _uuid(focus_bill):
        order = qs.filter(id=_uuid(focus_bill)).first()
        if order is not None:
            return order
    since = timezone.now() - timedelta(hours=RECENT_HOURS)
    seen = []
    for action in (PendingAction.objects.filter(requested_by=membership, status=PendingAction.Status.DONE,
                                                decided_at__gte=since).order_by("-decided_at")[:25]):
        found = order_of(action)
        if found:
            seen.append((action.decided_at, found))
            break
    qr = (OnlinePayment.objects.filter(created_by=membership, order__isnull=False, created_at__gte=since)
          .order_by("-created_at").first())
    if qr is not None:
        seen.append((qr.created_at, str(qr.order_id)))
    for _, found in sorted(seen, key=lambda s: s[0], reverse=True):
        order = qs.filter(id=found).first()
        if order is not None:
            return order
    return None


def resolve(op, path_params: dict, membership, focus_bill: str = "") -> dict:
    """path_params with the real bill id when the person meant 'it', 'the bill', 'the latest bill' or a bill number."""
    if not op.path.startswith(BILL_PATH):
        return path_params
    said = str(path_params.get("id") or "").strip()
    if _uuid(said):
        return path_params
    word = " ".join(said.lower().replace("#", " ").replace("number", " ").split())
    if word in LATEST or word.startswith(("latest", "last ")):
        order = _visible(membership).exclude(status="void").order_by("-created_at").first()
    elif re.search(r"\d", word):
        token = [t for t in word.split() if re.search(r"\d", t)][-1]
        order = _visible(membership).filter(bill_number__iendswith=token).order_by("-created_at").first()
    else:
        order = current_bill(membership, focus_bill)
    return {**path_params, "id": str(order.id)} if order is not None else path_params


def pay_guard(op, body: dict) -> str:
    """A spoken yes never marks UPI paid: only a UPI QR the payment provider confirmed can be taken as UPI."""
    if op.id != "orders_pay_create":
        return ""
    splits = [p for p in body.get("payments") or [] if isinstance(p, dict)]
    upi = body.get("method") == "upi" or any(p.get("method") == "upi" for p in splits)
    linked = body.get("online_payment") or any(p.get("online_payment") for p in splits)
    if upi and not linked:
        return ("UPI is confirmed only by the payment provider, never by a yes: call collect_upi to put the bill's QR "
                "up. The screen closes the bill by itself once the customer has paid.")
    return ""


def void_guard(op, path: str) -> str:
    """'Delete this draft' on a bill that is already paid: a paid bill isn't a draft and isn't deleted by voice; a
    refund is offered instead (the person can still cancel a paid bill on the Orders screen)."""
    if op.id != "orders_void_create":
        return ""
    found = ORDER_IN_PATH.match(path or "")
    if not found:
        return ""
    from sales.models import Order

    order = Order.objects.filter(id=found.group(1)).first()
    if order is None or order.status != Order.Status.PAID:
        return ""
    method = order.payments.values_list("method", flat=True).first() or "cash"
    return (f"Bill {order.bill_number} is already paid (₹{order.total_paise / 100:,.0f}), so it isn't a draft and "
            f"can't be deleted. Say so, and offer a refund instead: prepare_operation orders_refund_create for this "
            f"bill with full true, method {method} and a short reason, then 'Shall I?'.")


# The old ways to send a bill (no message log, no delivery status): a spoken send goes through the tracked one.
OLD_SENDS = {"orders_email_bill_create": "email", "orders_send_bill_create": "whatsapp"}


def reroute_send(args: dict) -> dict:
    """'Email it to priya@…' prepared as the old orders_email_bill_create (or orders_send_bill_create): the same send
    through messages_send_bill_create, which logs it in the customer's messages and reports what really happened
    (held while email isn't set up, never 'sent')."""
    channel = OLD_SENDS.get(str(args.get("operation_id") or ""))
    if channel is None:
        return args
    body = args.get("body") if isinstance(args.get("body"), dict) else {}
    path = args.get("path_params") if isinstance(args.get("path_params"), dict) else {}
    to = str(body.get("email") or body.get("phone") or body.get("to") or "").strip()
    order = str(path.get("id") or body.get("order") or "it")
    return {**args, "operation_id": "messages_send_bill_create", "path_params": {},
            "body": {"order": order, "channel": channel, **({"to": to} if to else {}),
                     **({"allow_unlisted": body["allow_unlisted"]} if "allow_unlisted" in body else {})},
            "recipients": str(args.get("recipients") or to)}


def save_email_first(action, membership) -> str:
    """'Email it to priya@…' for a paid bill whose customer has no email yet: the address they dictated, heard back
    and said yes to is saved on the customer first (as the till does), so the send can go to it. Returns it, or ''."""
    p = action.params or {}
    body = p.get("body") or {}
    to = str(body.get("to") or "").strip().lower()
    if p.get("operation_id") != "messages_send_bill_create" or body.get("channel") != "email" or "@" not in to:
        return ""
    from sales.models import Order

    from . import operations

    order = Order.objects.select_related("customer").filter(id=_uuid(body.get("order"))).first()
    if order is None or order.customer is None or (order.customer.email or "").strip():
        return ""
    status, _ = operations._call(membership, "PATCH", f"/api/customers/{order.customer_id}/", body={"email": to})
    return to if status < 400 else ""


def link_new_customer(action, membership, focus_bill: str = "") -> dict | None:
    """A customer added by voice while a bill with nobody on it is in front ('Create a bill for Rahul' → 'add him'):
    that bill is linked to them now (an open bill through its own change, the same as giving his number; a paid one
    directly), so the paid bill can be sent to them. Returns {order, note} or None."""
    from customers.models import Customer
    from sales.models import Order

    from . import operations

    p = action.params or {}
    if p.get("operation_id") != "customers_create":
        return None
    customer = Customer.objects.filter(id=_uuid((p.get("response") or {}).get("id"))).first()
    order = current_bill(membership, focus_bill)
    if customer is None or not customer.phone or order is None or order.customer_id:
        return None
    if order.status not in (Order.Status.OPEN, Order.Status.PAID):
        return None
    buyer = (order.customer_name or "").strip().lower().split()
    name = (customer.name or "").strip().lower().split()
    if buyer and name and buyer[0] != name[0]:
        return None  # the bill is for someone else
    if order.status == Order.Status.OPEN:
        status, out = operations._call(membership, "PATCH", f"/api/orders/{order.id}/",
                                       body={"customer_phone": customer.phone}, key=f"link-{action.id}")
        if status >= 400:
            return {"order": str(order.id), "note": "The new customer couldn't be put on the bill: "
                                                    f"{operations._words(out, status)}"}
    else:
        from sales.services import attach_customer

        attach_customer(order, customer.phone, membership)
    who = (customer.name or "The customer").split(" ")[0]
    return {"order": str(order.id), "note": f"{who} is now on this bill (number ending {customer.phone[-4:]}), so the "
                                            "paid bill can be sent to them. Say so in a few words and go on."}


def card_for_read(op, out, created: list | None) -> None:
    """A read Focus shows as a card: a bill's details (the bill card), pending bills, the last transactions."""
    kind = CARD_READS.get(op.id)
    if kind is None or created is None:
        return
    if kind == "bill_details":
        if isinstance(out, dict) and out.get("id"):
            created.append({"bill_details": out})
        return
    if kind in WHOLE:
        if isinstance(out, dict):  # the full answer (read itself trims long text for the model)
            created.append({"visual": {"type": kind, "data": {k: v for k, v in out.items() if k != "html"}}})
        return
    rows = out.get("results") if isinstance(out, dict) else out
    rows = rows if isinstance(rows, list) else []
    key = "bills" if kind == "open_bills" else "rows"
    created.append({"visual": {"type": kind, "data": {key: rows[:12], "count": len(rows)}}})


PREVIEWS = {"messages_bill_preview_retrieve": "messages_send_bill_create",
            "customers_message_preview_retrieve": "customers_send_message_create"}


def note_for_read(op, result: dict, out=None) -> None:
    """What the model should know after a read: a bill read is the current bill now; a message preview gives exactly
    what to send with (its fingerprint is never cut off by trimming, so it is never guessed)."""
    if op.id == "orders_details_retrieve" and isinstance(result.get("data"), dict):
        result["note"] = ("This bill's card is on the screen and it is now the current bill: 'it' and 'the bill' mean "
                          "this one.")
    if op.id == "home_eod_report_retrieve" and isinstance(out, dict):
        change = (out.get("comparison") or {}).get("change_pct")
        result["note"] = (f"The report card is on the screen. Say '{out.get('headline') or ''}'"
                          + (f" and that it is {abs(change)}% {'up' if change >= 0 else 'down'} on yesterday"
                             if isinstance(change, int | float) else "")
                          + " in one or two sentences, then offer: 'Want the detailed report by email?'")
    if op.id == "marketing_campaigns_preview_retrieve" and isinstance(out, dict) and out.get("fingerprint"):
        result["send_with"] = {"fingerprint": out["fingerprint"]}
        result["note"] = (f"The campaign preview is on the screen. Say it goes to {out.get('to_count', 0)} people who "
                          f"said yes, {out.get('left_today', 0)} can go today"
                          + ("" if out.get("email_ready") else ", and that email isn't set up, so every email will "
                             "be held, not sent")
                          + ". To send, only after a clear yes: prepare_operation marketing_campaigns_send_create for "
                            "this campaign with body send_with and recipients 'N customers who said yes', then "
                            "confirm_action.")
    send_op = PREVIEWS.get(op.id)
    if send_op and isinstance(out, dict) and out.get("fingerprint") and out.get("can_send"):
        bill = next((a.get("order") for a in out.get("attachments") or [] if isinstance(a, dict)), "") or ""
        result["send_with"] = {k: v for k, v in {
            "order": bill if send_op == "messages_send_bill_create" else None,
            "bill": bill if send_op == "customers_send_message_create" and bill else None,
            "channel": out.get("channel"), "to": out.get("to"), "template": out.get("template") or None,
            "fingerprint": out["fingerprint"]}.items() if v}
        if isinstance(result.get("data"), dict):
            result["data"].pop("next", None)
        result["note"] = (f"The message card is on the screen. Ask 'Shall I send it?' (say who and how). Only after a "
                          f"clear yes: prepare_operation {send_op} with exactly send_with as its body (recipients = "
                          f"the number or email), then confirm_action on that same yes.")


def bill_facts(details: dict) -> dict:
    """The bill in a few facts for the model: who, total, GST, status and its QR."""
    qr = next((q for q in details.get("upi") or [] if q.get("status") == "pending"), None)
    return {"id": details.get("id"), "name": details.get("customer_name") or details.get("resource_name") or "",
            "status": details.get("status"), "total_rupees": round((details.get("total_paise") or 0) / 100, 2),
            "gst_rupees": round((details.get("gst_paise") or 0) / 100, 2), "gst_split": details.get("gst_split") or "",
            "lines": [f"{line.get('qty')} × {line.get('name')} ({line.get('gst')})" for line in
                      (details.get("lines") or [])[:4]],
            "upi_qr": "waiting on the screen" if qr else "", "bill_number": details.get("bill_number") or ""}


def details(membership, order_id: str) -> dict | None:
    """A bill's details as its card shows them (the same read the screen makes), or None."""
    from . import operations

    status, out = operations._call(membership, "GET", f"/api/orders/{order_id}/details/")
    if status >= 400 or not isinstance(out, dict):
        return None
    from sales.models import Order

    order = Order.objects.filter(id=order_id).first()
    if order is not None:
        if order.status == Order.Status.PAID:
            from sales.services import bill_link

            out["bill_url"] = bill_link(order)  # the bill to view or print
        out["customer_phone_end"] = "".join(ch for ch in (order.customer_phone or "") if ch.isdigit())[-4:]
        out["business"] = order.location.name if order.location_id else ""
        if order.status == Order.Status.OPEN:
            out["pay_options"] = pay_options(order)
    return out


def pay_options(order) -> list[dict]:
    """How this bill can be paid here: only the methods the business takes and has set up."""
    from sales import upi
    from sales.services import sales_settings

    taken = list(sales_settings().payment_methods)
    out = []
    for method in taken:
        if method == "upi" and not upi.available():
            continue
        if method == "udhaar" and not order.customer_id and not order.customer_phone:
            continue
        note = {"upi": "a QR on the screen; paid only when the bank confirms", "card": "recorded by hand (no card "
                "machine link)", "udhaar": "pay later, on the customer's account", "cash": ""}.get(method, "")
        out.append({"method": method, "note": note})
    return out


def ask_payment(order, output: dict) -> dict:
    """After the yes that saved an open bill: the payment question (no QR until they choose UPI)."""
    options = pay_options(order)
    names = {"upi": "UPI QR", "cash": "cash", "card": "card", "udhaar": "udhaar (pay later)"}
    said = ", ".join(names.get(o["method"], o["method"]) for o in options) or "cash"
    output["next"] = (f"Saved as an open bill for ₹{order.total_paise / 100:,.0f} (its number comes when it is paid). "
                      f"Now ask how they'd like to receive it: {said}. Ask only that. If they already said how (by "
                      f"UPI, take cash), don't ask again: go straight on (collect_upi; or take_payment with method "
                      f"cash, then only 'Have you received ₹{order.total_paise / 100:,.0f} in cash?').")
    output["payment_methods"] = [o["method"] for o in options]
    return {"pay_options": options}


def send_offer(order, output: dict) -> None:
    """After it is paid: offer the bill on WhatsApp or email, saying where it would go (or that it already went on its
    own, when the business sends bills after payment)."""
    # A person by their first name; a company ("First Test Co") by its whole name.
    name = (order.customer_name or "").strip()
    who = (name.split(" ")[0] if order.customer_id else name) or "the customer"
    phone = "".join(ch for ch in (order.customer_phone or "") if ch.isdigit())
    to = f" (number ending {phone[-4:]})" if len(phone) >= 10 else " (ask for their number or email)"
    said = f"Paid: bill {order.bill_number} for ₹{order.total_paise / 100:,.0f}. The final bill is on the screen. "
    auto = _auto_sent(order)
    if auto is not None:
        output["next"] = (said + f"Say the amount was received and the bill number. The bill already went to {who} on "
                          f"WhatsApp on its own ({auto}); say so in a few words and offer it by email too.")
        return
    output["next"] = (said + "Say the amount was received and the bill number, then ask: 'Shall I send the paid bill "
                      f"to {who} on WhatsApp or email?'{to}. Always ask it: the job isn't finished until it is asked.")
    output["say"] = (f"₹{order.total_paise / 100:,.0f} received, bill {order.bill_number}. Shall I send the paid bill to "
                     f"{who} on WhatsApp or email?")


def _auto_sent(order) -> str | None:
    """How far the bill sent on its own after payment got ('sent', 'queued'…), or None when it didn't go (held back,
    failed, or not sent at all): then Vidhura offers to send it."""
    if not order.customer_id:
        return None
    from messaging.models import CustomerMessage

    since = timezone.now() - timedelta(minutes=10)
    msg = (CustomerMessage.objects.filter(customer_id=order.customer_id, channel="whatsapp", created_at__gte=since,
                                          status__in=("queued", "sent", "delivered", "read"))
           .order_by("-created_at").first())
    if msg is None or not any(str(a.get("order")) == str(order.id) for a in msg.attachments or []
                              if isinstance(a, dict)):
        return None
    return msg.status


def fill_order(op, given: dict, membership, focus_bill: str = "") -> dict:
    """The bill to send ("send the paid bill", "send it"): the current bill when none (or 'it', 'last') is named."""
    if op.id not in ORDER_INPUT:
        return given
    if op.id == "messages_send_bill_create" and given.get("fingerprint"):
        if not re.fullmatch(r"[0-9a-f]{12}", str(given["fingerprint"])):
            given = {k: v for k, v in given.items() if k != "fingerprint"}  # a made-up one ("preview"): left out
    said = str(given.get("order") or "").strip()
    if _uuid(said):
        return given
    order = None
    if re.search(r"\d{2,}", said):  # a bill number ("INDI/2627/01779", "bill 1779")
        token = [t for t in re.split(r"[\s#]+", said) if re.search(r"\d", t)][-1]
        order = _visible(membership).filter(bill_number__iendswith=token).order_by("-created_at").first()
    order = order or current_bill(membership, focus_bill)
    return {**given, "order": str(order.id)} if order is not None else given


def default_outlet(op, given: dict, membership) -> dict:
    """An amount bill with no outlet named and no outlet in front: the first outlet this person works at (the same one
    create_bill uses), so the bill is never stuck on 'which outlet?'."""
    if op.id != "orders_amount_create" or given.get("location"):
        return given
    from tenancy.models import Location

    outlets = Location.objects.filter(is_active=True).order_by("created_at")
    if not getattr(membership, "all_locations", True):
        outlets = outlets.filter(id__in=membership.location_ids())
    first = outlets.first()
    return {**given, "location": str(first.id)} if first is not None else given
