"""Guided jobs in Focus mode: one place that knows where a job of several steps is, what is still missing and what
comes next.

A job (a bill through payment and sending, a new customer, a message, an expense, a task, anything else in the app)
is kept per person in the database, so a reconnect carries on from the right step. Each kind of job is declared
below: its details (slots), which are required, their defaults, and the order of its steps. The manager never does
anything itself: it says what to ask next (one question at a time, only for what is missing) or which existing tool
to run with which inputs. The voice model still runs that tool, and every change still waits for the person's yes
(prepare_operation / create_bill / take_payment / send_bill, then confirm_action). Progress is read back from the
real records (the waiting actions, the bill, its UPI QR, the send) every time, so it stays right even when a step was
done without telling the manager.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from .models import FocusWorkflow, PendingAction

STALE = timedelta(minutes=90)  # an active job nobody touched for this long is treated as dropped
PENDING_FRESH = timedelta(minutes=10)  # a "Shall I?" this recent counts as a job under way
QR_FRESH = timedelta(minutes=15)


@dataclass(frozen=True)
class Slot:
    name: str
    ask: str = ""  # the one question for it ("" = never asked, it has a default or comes later)
    required: bool = True
    default: str = ""  # said in the job's facts so the model knows what will be used


@dataclass(frozen=True)
class Flow:
    kind: str
    title: str
    words: tuple  # how a goal names this kind of job
    slots: tuple
    steps: tuple
    uses: str  # the tool or operation its main step runs


FLOWS = {f.kind: f for f in (
    Flow("bill", "Bill to payment", ("bill", "invoice", "charge", "receipt"), (
        Slot("customer", required=False),
        Slot("items", required=False),
        Slot("table", required=False),
        Slot("description", "What's the bill for?"),
        Slot("amount_rupees", "How much is it?"),
        Slot("gst", "Should I add GST on top, is it included, or no GST?"),
        Slot("payment_method", required=False),
        Slot("send", required=False),
        Slot("phone", required=False),
    ), ("customer", "details", "prepare", "confirm", "payment", "collect", "verify", "send_offer", "send", "done"),
        "prepare_operation orders_amount_create (menu items: create_bill), collect_upi, take_payment, send_bill"),
    Flow("customer", "Add a customer", ("add customer", "new customer", "save customer", "add a customer",
                                        "save his number", "save her number"), (
        Slot("name", "What's the customer's name?"),
        Slot("phone", "What's their phone number?"),
        Slot("email", required=False),
    ), ("details", "prepare", "confirm", "done"), "prepare_operation customers_create"),
    Flow("message", "Message a customer", ("message", "whatsapp", "remind", "text ", "send a note"), (
        Slot("customer", "Who should I send it to?"),
        Slot("text", "What should the message say?"),
        Slot("channel", required=False, default="whatsapp"),
    ), ("customer", "details", "prepare", "confirm", "status", "done"),
        "read customers_message_preview_retrieve, prepare_operation customers_send_message_create"),
    Flow("expense", "Record an expense", ("expense", "paid ", "spent", "bought"), (
        Slot("amount_rupees", "How much was it?"),
        Slot("category", "What was it for?"),
        Slot("vendor", required=False),
        Slot("spent_on", required=False, default="today"),
        Slot("paid_by", required=False),
    ), ("details", "prepare", "confirm", "done"), "prepare_operation money_expenses_create"),
    Flow("task", "Add a task", ("task", "to-do", "todo", "to do"), (
        Slot("title", "What's the task?"),
        Slot("due_time", required=False),
    ), ("details", "prepare", "confirm", "done"), "add_task"),
    Flow("operation", "Something else in the app", (), (), ("find", "prepare", "confirm", "done"),
         "find_operations, read, prepare_operation"),
)}
# Shifts, leave, purchases, reports and the rest run as "operation" with a hint of where to look.
OPERATION_HINTS = {"shift": "add a staff shift", "leave": "approve leave", "purchase": "record a stock purchase",
                   "purchase order": "draft a purchase order", "report": "sales report"}


# ---- reading what people say ---------------------------------------------------------------------------------------

def _rupees(value) -> float | None:
    """₹5,000, '5000', '5k', 'Rs 1.5 lakh', 6000 → rupees; None when there is no amount."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value) if value > 0 else None
    text = str(value or "").lower().replace(",", "")
    found = re.search(r"(\d+(?:\.\d+)?)\s*(k|thousand|lakh|lac)?\b", text)
    if not found:
        return None
    try:
        amount = Decimal(found.group(1))
    except InvalidOperation:
        return None
    amount *= {"k": 1000, "thousand": 1000, "lakh": 100000, "lac": 100000}.get(found.group(2) or "", 1)
    return float(amount) if amount > 0 else None


def _gst(value) -> str:
    text = str(value or "").lower()
    if not text:
        return ""
    if any(w in text for w in ("no gst", "without", "none", "no tax", "exempt", "nil")) or text.strip() in ("no", "n"):
        return "none"
    if any(w in text for w in ("includ", "inclusive", "with gst included")):
        return "included"
    if any(w in text for w in ("add", "plus", "extra", "on top", "exclusive", "yes", "with gst", "18", "gst")):
        return "add"
    return ""


def _method(value) -> str:
    text = str(value or "").lower()
    for word, method in (("upi", "upi"), ("qr", "upi"), ("gpay", "upi"), ("google pay", "upi"), ("phonepe", "upi"),
                         ("paytm", "upi"), ("cash", "cash"), ("card", "card"), ("udhaar", "udhaar"),
                         ("credit", "udhaar"), ("later", "udhaar")):
        if word in text:
            return method
    return ""


def _yes_no(value):
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if not text:
        return None
    if re.search(r"\b(no|nah|nope|don't|dont|skip|not now|never|cancel|na)\b", text) or text in ("nahi", "illa"):
        return False
    if re.search(r"\b(yes|yeah|yep|sure|ok|okay|go ahead|please|haan|ha|send|do it|confirm|use)\b", text):
        return True
    return None


def _digits(value) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _phone(value) -> str:
    from .operations import _phone as norm

    d = _digits(value)
    return norm(value) if len(d) >= 10 else ""


def _clean(kind: str, slots: dict) -> dict:
    """The slots as the manager keeps them: amounts in rupees, gst add|included|none, method upi|cash|card|udhaar,
    yes/no as booleans, phone numbers as +91XXXXXXXXXX. Unknown or empty values are dropped."""
    out = {}
    for key, value in (slots or {}).items():
        if value in (None, "", [], {}):
            continue
        key = {"amount": "amount_rupees", "price": "amount_rupees", "total": "amount_rupees", "what": "description",
               "for": "description", "method": "payment_method", "payment": "payment_method", "name": "name",
               "customer_name": "customer", "buyer_name": "customer", "who": "customer", "number": "phone",
               "mobile": "phone", "message": "text", "task": "title"}.get(key, key)
        if key == "amount_rupees":
            value = _rupees(value)
        elif key == "gst":
            value = _gst(value)
        elif key == "payment_method":
            value = _method(value)
        elif key in ("send", "use_customer", "save_customer"):
            value = _yes_no(value)
        elif key == "phone":
            value = _phone(value) or None
        elif key == "items":
            value = [i for i in value if isinstance(i, dict) and i.get("name")] if isinstance(value, list) else None
        elif isinstance(value, str):
            value = " ".join(value.split())[:160]
        if value not in (None, "", []):
            out[key] = value
    if kind == "customer" and out.get("customer") and not out.get("name"):
        out["name"] = out.pop("customer")
    if kind in ("bill", "message") and out.get("name") and not out.get("customer"):
        out["customer"] = out.pop("name")
    if kind == "expense" and not out.get("category") and (out.get("description") or out.get("note")):
        # "₹50 for tea for staff": what it was for is the category's words (matched to a category when prepared).
        out["category"] = out.get("description") or out.get("note")
    return out


# What an expense was for, in everyday words, and the category it goes under (by its main), when no category name
# matches; anything else goes under admin and other. The words are kept on the expense as its note.
EXPENSE_WORDS = (
    ("rent", ("rent",)),
    ("utilities", ("electric", "power bill", "water bill", "gas", "internet", "wifi", "broadband", "phone bill")),
    ("repairs", ("repair", "fix", "plumb", "maintenance", "servicing")),
    ("marketing", ("poster", "flyer", "banner", "advert", "promotion", "instagram", "marketing")),
    ("packaging", ("packag", "carry bag", "box", "container", "parcel")),
    ("salaries", ("salary", "salaries", "wage")),
    ("supplies", ("tea", "coffee", "milk", "sugar", "snack", "biscuit", "water can", "clean", "soap", "towel",
                  "tissue", "grocer", "vegetable", "ingredient", "supplies", "shampoo", "product")),
)


def _expense_category(said: str):
    from money.models import ExpenseCategory

    low = f" {said.lower()} "
    main = next((m for m, words in EXPENSE_WORDS if any(w in low for w in words)), "admin")
    active = ExpenseCategory.objects.filter(is_active=True)
    return active.filter(main=main).first() or active.filter(main="admin").first()


COMPANY = re.compile(r"\b(company|co|pvt|private|ltd|limited|llp|traders|enterprises?|industries|solutions|services|"
                     r"technologies|tech|agency|associates|corporation|corp|inc|group|stores?|mart|hotel|clinic)\b",
                     re.IGNORECASE)


def _from_goal(kind: str, goal: str) -> dict:
    """Details said in the goal sentence itself, in case they weren't passed as slots ('…₹5,000, no GST, by UPI')."""
    out: dict = {}
    text = goal or ""
    low = text.lower()
    if kind in ("bill", "expense"):
        money = re.search(r"(?:₹|rs\.?|inr|rupees?)\s*([\d,]+(?:\.\d+)?\s*(?:k|lakh)?)|([\d,]+(?:\.\d+)?)\s*(?:rupees|rs\b|k\b)",
                          low)
        if money:
            out["amount_rupees"] = _rupees(money.group(1) or money.group(2) + ("k" if "k" in money.group(0) else ""))
    if kind == "bill":
        if "gst" in low:
            out["gst"] = _gst(low[max(0, low.find("gst") - 25): low.find("gst") + 12])
        method = _method(re.sub(r"\bcredit card\b", "card", low)) if re.search(
            r"\b(upi|qr|cash|card|gpay|phonepe|paytm)\b", low) else ""
        if method:
            out["payment_method"] = method
        who = re.search(r"\b(?:for|to)\s+([A-Z][\w.&']*(?:\s+[A-Z][\w.&']*){0,3})", text)
        name = who.group(1).rstrip(".'") if who else ""
        if name and name.split(" ")[0].lower() not in ("table", "chair", "room", "counter", "the", "a", "an", "upi"):
            out["customer"] = name
        what = re.search(r"\bfor\s+((?!a\b|an\b|the\b|upi\b|cash\b)[a-z][a-z &'-]{2,60}?)\s*(?:,|\.|$|\s+(?:for|of|at|"
                         r"worth|₹|rs|rupees|and|with|without|no|plus)\b)", text)
        if what:
            out["description"] = what.group(1).strip().capitalize()
    return {k: v for k, v in out.items() if v}


def kind_of(goal: str, kind: str = "") -> str:
    if kind in FLOWS:
        return kind
    low = f" {(goal or '').lower()} "
    for flow in ("customer", "bill", "message", "expense", "task"):
        if any(w in low for w in FLOWS[flow].words):
            return flow
    return "operation"


# ---- the job itself ------------------------------------------------------------------------------------------------

def active(membership) -> FocusWorkflow | None:
    """This person's job under way (or paused), if it was touched recently; an old one is closed as dropped."""
    wf = (FocusWorkflow.objects.filter(membership=membership, status__in=[FocusWorkflow.Status.ACTIVE,
                                                                          FocusWorkflow.Status.PAUSED])
          .order_by("-updated_at").first())
    if wf is not None and wf.updated_at < timezone.now() - STALE:
        wf.status, wf.note = FocusWorkflow.Status.CANCELLED, "Dropped: nothing happened for a while."
        wf.save(update_fields=["status", "note", "updated_at"])
        return None
    return wf


def busy(membership) -> dict:
    """Is this person in the middle of something? A job under way, a 'Shall I?' waiting, or a UPI QR waiting."""
    from sales.models import OnlinePayment

    now = timezone.now()
    wf = active(membership)
    if wf is not None and wf.status == FocusWorkflow.Status.ACTIVE:
        advance(wf)  # a bill turned down, or paid and sent, ends the job
    if wf is not None and wf.status == FocusWorkflow.Status.ACTIVE:
        return {"busy": True, "why": f"a {FLOWS[wf.kind].title.lower()} is under way", "step": wf.step}
    if PendingAction.objects.filter(requested_by=membership, status=PendingAction.Status.PENDING,
                                    created_at__gte=now - PENDING_FRESH).exists():
        return {"busy": True, "why": "something is waiting for a yes"}
    if OnlinePayment.objects.filter(created_by=membership, status=OnlinePayment.Status.PENDING,
                                    created_at__gte=now - QR_FRESH, expires_at__gt=now).exists():
        return {"busy": True, "why": "a UPI QR is waiting to be paid"}
    return {"busy": False}


def _actions(wf) -> dict:
    """The latest action of each kind this job made (since it started): bill, change, pay, send, customer, main."""
    out: dict = {}
    since = wf.created_at - timedelta(seconds=30)  # a bill prepared just before the job was started counts
    before = (FocusWorkflow.objects.filter(membership=wf.membership, created_at__lt=wf.created_at)
              .exclude(id=wf.id).order_by("-created_at").first())
    if before is not None:  # ...but never one that belonged to the job before it
        since = max(since, min(before.updated_at, wf.created_at))
    items = bool(wf.slots.get("items"))
    who = str(wf.slots.get("customer") or "").lower().split(" ")[0]
    for a in PendingAction.objects.filter(requested_by=wf.membership, created_at__gte=since).order_by("created_at"):
        p = a.params or {}
        op = str(p.get("operation_id") or "")
        if a.kind == PendingAction.Kind.HOLD_BILL or op in ("orders_amount_create", "orders_create"):
            # Only this job's own bill: the right kind (menu items or an amount), for the same person. Another bill
            # made meanwhile ("two cappuccinos for table 4") is not this job's.
            if items != (a.kind == PendingAction.Kind.HOLD_BILL):
                continue
            buyer = str(((p.get("body") or {}).get("buyer_name")) or "").lower()
            if not items and who and buyer and who not in buyer:
                continue
            out["bill"] = a
            if a.status == PendingAction.Status.DONE:
                out["bill_done"] = a  # the bill this job saved (a later attempt doesn't replace it)
        elif op == "orders_partial_update":
            out["change"] = a
        elif a.kind == PendingAction.Kind.SETTLE_BILL or op == "orders_pay_create":
            out["pay"] = a
        elif a.kind == PendingAction.Kind.SEND_BILL or op in ("messages_send_bill_create", "orders_send_bill_create",
                                                               "orders_email_bill_create"):
            out["send"] = a
        elif op == "customers_create":
            out["customer"] = a
        elif op == "customers_send_message_create":
            out["message"] = a
        elif op == "orders_void_create":
            out["void"] = a
        if a.kind == PendingAction.Kind.ADD_TASK or op in ("money_expenses_create", "tasks_create") or (
                wf.kind == "operation" and a.kind == PendingAction.Kind.API_OPERATION):
            out["main"] = a
    return out


def _ask(step: str, question: str, slot: str, **extra) -> tuple[str, dict]:
    return step, {"ask": question, "slot": slot, **extra}


def _do(step: str, tool: str, args: dict, then: str, **extra) -> tuple[str, dict]:
    return step, {"do": {"tool": tool, "args": args}, "then_say": then, **extra}


def _wait_yes(step: str, action, question: str) -> tuple[str, dict]:
    return step, {"waiting_for_yes": {"action_id": str(action.id), "summary": action.summary},
                  "ask": question, "on_yes": {"tool": "confirm_action", "args": {"action_id": str(action.id)}},
                  "on_no": {"tool": "cancel_action", "args": {"action_id": str(action.id)}}}


def _done(wf, say: str) -> tuple[str, dict]:
    wf.status = FocusWorkflow.Status.DONE
    return "done", {"say": say, "then": "Ask 'Anything else?' in a few words. The job is finished."}


def _dropped(wf, say: str) -> tuple[str, dict]:
    wf.status = FocusWorkflow.Status.CANCELLED
    wf.note = say[:300]
    return "done", {"say": say}


def _rs(rupees) -> str:
    return f"₹{float(rupees):,.0f}" if float(rupees) == int(float(rupees)) else f"₹{float(rupees):,.2f}"


def _first(name: str) -> str:
    return (name or "").split(" ")[0] if name and not COMPANY.search(name) else (name or "the customer")


# ---- bills ---------------------------------------------------------------------------------------------------------

def _check_customer(wf) -> None:
    """Look the bill's person up once among the customers: one, several or none (a company needs no lookup)."""
    from customers.models import Customer

    name = str(wf.slots.get("customer") or "").strip()
    links = wf.links
    if not name or links.get("customer_checked") == name:
        return
    links["customer_checked"] = name
    if COMPANY.search(name):
        links["customer_status"] = "company"
        return
    rows = list(Customer.objects.filter(name__icontains=name).order_by("-last_visit_at")[:6])
    if not rows and " " in name:
        rows = list(Customer.objects.filter(name__istartswith=name.split(" ")[0]).order_by("-last_visit_at")[:6])
    links["customer_matches"] = [{"id": str(c.id), "name": c.name, "phone": c.phone, "end": _digits(c.phone)[-4:]}
                                 for c in rows]
    links["customer_status"] = "one" if len(rows) == 1 else "many" if rows else "not_found"


def _picked_customer(wf) -> dict | None:
    """The customer the person agreed to use (one found and 'yes', or picked by the last digits)."""
    matches = wf.links.get("customer_matches") or []
    said = _digits(wf.slots.get("phone"))[-10:]

    def same(m) -> bool:  # a number they gave for this bill that isn't theirs means it's someone else
        return not said or _digits(m["phone"])[-10:] == said

    if wf.links.get("customer_status") == "one" and wf.slots.get("use_customer") is True and same(matches[0]):
        return matches[0]
    pick = _digits(wf.slots.get("customer_pick"))
    if pick:
        return next((m for m in matches if (m["end"].endswith(pick[-4:]) or _digits(m["phone"]).endswith(pick))
                     and same(m)), None)
    added = wf.links.get("customer_added")
    return added if isinstance(added, dict) else None


def _bill_body(wf) -> dict:
    s = wf.slots
    body = {"amount_rupees": s["amount_rupees"], "description": s.get("description", ""), "gst": s.get("gst", "")}
    picked = _picked_customer(wf)
    who = (picked or {}).get("name") or s.get("customer") or ""
    if who:
        body["buyer_name"] = who
    phone = s.get("phone") or (picked or {}).get("phone") or ""  # a number they said wins
    if phone:
        body["customer_phone"] = phone
    return {k: v for k, v in body.items() if v not in ("", None)}


def _bill_words(wf) -> str:
    s = wf.slots
    who = (_picked_customer(wf) or {}).get("name") or s.get("customer") or ""
    gst = {"none": "no GST", "add": "plus GST", "included": "GST included"}.get(s.get("gst", ""), "")
    bits = [f"for {who}" if who else "", s.get("description", ""),
            _rs(s["amount_rupees"]) if s.get("amount_rupees") else "", gst]
    return ", ".join(b for b in bits if b)


def _body_differs(action, body: dict) -> bool:
    """A waiting bill whose inputs no longer match what the person wants now (they changed the amount, GST...)."""
    have = (action.params or {}).get("body") or {}
    if round(float(body["amount_rupees"]) * 100) != int(have.get("amount_paise") or 0):
        return True
    return any(str(have.get(k) or "") != str(body.get(k) or "") for k in ("gst", "description", "buyer_name")
               if body.get(k))


def _adopt(wf, action) -> None:
    """Details a bill prepared directly (without asking the manager) already carries: they count as said."""
    body = (action.params or {}).get("body") or {}
    s = wf.slots
    if not s.get("amount_rupees") and body.get("amount_paise"):
        s["amount_rupees"] = int(body["amount_paise"]) / 100
    for key, slot in (("gst", "gst"), ("description", "description"), ("buyer_name", "customer")):
        if not s.get(slot) and body.get(key):
            s[slot] = body[key]


def _saved_sig(wf) -> dict:
    return wf.links.get("saved") or {}


def _changes(wf) -> dict:
    """What the person changed after the bill was saved ('actually make it ₹6,000'), as orders_partial_update inputs."""
    saved, s = _saved_sig(wf), wf.slots
    out = {}
    if s.get("amount_rupees") and round(float(s["amount_rupees"]) * 100) != int(saved.get("amount_paise") or 0):
        out["amount_rupees"] = s["amount_rupees"]
    for key in ("gst", "description"):
        if s.get(key) and str(s[key]) != str(saved.get(key) or ""):
            out[key] = s[key]
    return out


def _bill_next(wf, ctx) -> tuple[str, dict]:
    from sales.models import OnlinePayment, Order

    from . import bills

    s, links = wf.slots, wf.links
    acts = _actions(wf)
    bill_act = acts.get("bill")
    order = None
    if links.get("order"):
        order = Order.objects.filter(id=links["order"]).first()
    if order is None and acts.get("bill_done") is not None:
        bill_act = acts["bill_done"]
        found = bills.order_of(bill_act)
        order = Order.objects.filter(id=found).first() if found else None
        if order is not None:
            links["order"] = str(order.id)
            body = (bill_act.params or {}).get("body") or {}
            links["saved"] = {k: body.get(k) for k in ("amount_paise", "gst", "description")}
    if order is not None and order.status == Order.Status.VOID:
        return _dropped(wf, "The bill was cancelled.")
    if order is not None and order.refunded_paise and order.refunded_paise >= order.total_paise:
        return _dropped(wf, "The bill was refunded in full.")  # nothing left to send or collect: the job ends

    if order is None:
        # 1. Who it is for: one question only when a saved customer matches.
        _check_customer(wf)
        status = links.get("customer_status")
        matches = links.get("customer_matches") or []
        if status == "one" and s.get("use_customer") is None and not s.get("phone"):
            m = matches[0]
            return _ask("customer", f"I found {m['name']}, number ending {m['end']}. Use their details?",
                        "use_customer")
        if status == "many" and not _picked_customer(wf) and not s.get("phone"):
            ends = ", ".join(m["end"] for m in matches[:4])
            return _ask("customer", f"I found {len(matches)} customers called {s['customer']}, numbers ending {ends}. "
                                    "Which one?", "customer_pick")
        heads_up = (f"{s['customer']} isn't saved as a customer yet, so I'll just put the name on the bill. "
                    if status == "not_found" and not links.get("told_not_found") else "")
        # 2. A bill of menu items goes through create_bill.
        if s.get("items"):
            if bill_act is not None and bill_act.status == PendingAction.Status.PENDING:
                return _wait_yes("confirm", bill_act, "Confirm the bill, or change something?")
            if bill_act is not None and bill_act.status in (PendingAction.Status.CANCELLED,
                                                            PendingAction.Status.FAILED) and not links.get("redo"):
                return _dropped(wf, "Okay, the bill was dropped.")
            args = {"items": s["items"], **({"table": s["table"]} if s.get("table") else {}),
                    **({"phone": s["phone"]} if s.get("phone") else {})}
            return _do("prepare", "create_bill", args, "Read the bill back in one line and ask 'Confirm it?'")
        # 3. A bill for an amount: what for, how much, GST. One question at a time.
        if bill_act is not None:
            _adopt(wf, bill_act)
        for slot in FLOWS["bill"].slots:
            if _needed(wf, slot) and (bill_act is None or slot.name == "amount_rupees"):
                if heads_up:
                    links["told_not_found"] = True
                return _ask("details", heads_up + slot.ask, slot.name)
        body = _bill_body(wf)
        # 4. The preview waits for a yes; a change before the yes replaces it.
        if bill_act is not None and bill_act.status == PendingAction.Status.PENDING:
            if _body_differs(bill_act, body):
                links["redo"] = _sig(body)
                return "confirm", {"do": [{"tool": "cancel_action", "args": {"action_id": str(bill_act.id)}},
                                          {"tool": "prepare_operation", "args": {
                                              "operation_id": "orders_amount_create", "body": body,
                                              "summary": f"Bill {_bill_words(wf)}"[:200]}}],
                                   "then_say": f"Updated: {_bill_words(wf)}. Confirm it?"}
            return _wait_yes("confirm", bill_act, f"Your bill is ready: {_bill_words(wf)}. Confirm it, or change "
                                                  "something?")
        if bill_act is not None and bill_act.status in (PendingAction.Status.CANCELLED, PendingAction.Status.FAILED) \
                and not _body_differs(bill_act, body):  # turned down (or refused) as it was, not for a change
            if bill_act.status == PendingAction.Status.FAILED:
                return _dropped(wf, f"The bill couldn't be made: {bill_act.result or 'it was refused'}.")
            return _dropped(wf, "Okay, I've dropped that bill. Nothing was saved.")
        links["redo"] = _sig(body)
        if heads_up:
            links["told_not_found"] = True
        return _do("prepare", "prepare_operation", {"operation_id": "orders_amount_create", "body": body,
                                                    "summary": f"Bill {_bill_words(wf)}"[:200]},
                   f"{heads_up}Your bill is ready: {_bill_words(wf)}. Confirm it, or change something?")

    total = order.total_paise / 100
    if order.status == Order.Status.OPEN:
        # A change after it was saved: the open bill is changed (a QR already up is swapped for the new total).
        change_act = acts.get("change")
        if change_act is not None and change_act.status == PendingAction.Status.PENDING:
            return _wait_yes("confirm", change_act, "Shall I make that change to the bill?")
        if change_act is not None and change_act.status == PendingAction.Status.DONE and \
                links.get("change_seen") != str(change_act.id):
            links["change_seen"] = str(change_act.id)
            body = (change_act.params or {}).get("body") or {}
            saved = dict(_saved_sig(wf))
            saved.update({k: body[k] for k in ("amount_paise", "gst", "description") if k in body})
            links["saved"] = saved
        change = _changes(wf) if not s.get("items") else {}
        if change and not (change_act is not None and change_act.status == PendingAction.Status.CANCELLED
                           and links.get("change_refused") == _sig(change)):
            if change_act is not None and change_act.status == PendingAction.Status.CANCELLED:
                links["change_refused"] = _sig(change)
            words = ", ".join(_rs(v) if k == "amount_rupees" else f"{k} {v}" for k, v in change.items())
            return _do("change", "prepare_operation", {"operation_id": "orders_partial_update",
                                                      "path_params": {"id": str(order.id)}, "body": change,
                                                      "summary": f"Change the bill: {words}"[:200]},
                       f"I'll change the bill to {words}. Shall I?")
        method = s.get("payment_method")
        if not method:
            names = {"upi": "UPI QR", "cash": "cash", "card": "card", "udhaar": "udhaar"}
            said = ", ".join(names.get(o["method"], o["method"]) for o in bills.pay_options(order)) or "cash"
            return _ask("payment", f"Saved for {_rs(total)}. How would you like to receive it: {said}?",
                        "payment_method")
        if method == "upi":
            qr = (order.online_payments.filter(status=OnlinePayment.Status.PENDING, amount_paise=order.total_paise)
                  .order_by("-created_at").first())
            if qr is not None:
                links["qr"] = str(qr.id)
                from sales import upi

                test = (" It is a TEST QR: when the person says the customer paid, call mark_upi_paid_test."
                        if upi.sandbox() else "")
                return "verify", {"wait": f"The UPI QR for {_rs(total)} is on the screen. It is paid only when the "
                                          "bank confirms; the screen closes the bill by itself and tells you." + test,
                                  "say": "Nothing to ask. Wait for the payment."}
            return _do("collect", "collect_upi", {}, f"Say the total {_rs(total)} and that the customer can scan the "
                                                     "QR to pay. Ask nothing.")
        pay_act = acts.get("pay")
        if pay_act is not None and pay_act.status == PendingAction.Status.PENDING:
            question = (f"Have you received {_rs(total)} in cash?" if method == "cash" else
                        f"Did the card payment of {_rs(total)} go through?")
            return _wait_yes("verify", pay_act, question)
        if method in ("cash", "card"):
            return _do("collect", "take_payment", {"method": method},
                       f"Have you received {_rs(total)} in cash?" if method == "cash"
                       else f"Did the card payment of {_rs(total)} go through?")
        return _do("collect", "prepare_operation", {"operation_id": "orders_pay_create",
                                                    "path_params": {"id": str(order.id)},
                                                    "body": {"method": "udhaar"},
                                                    "summary": f"Put {_rs(total)} on udhaar"},
                   f"I'll put {_rs(total)} on the customer's udhaar. Shall I?")

    # Paid: show it, offer to send it, send it after a yes, and say what really happened.
    if order.status != Order.Status.PAID:
        return _dropped(wf, "The bill isn't open any more.")
    who = _first(order.customer_name or s.get("customer") or "")
    send_act = acts.get("send")
    if send_act is not None and send_act.status in (PendingAction.Status.DONE, PendingAction.Status.FAILED):
        from .realtime import _delivery_words

        return _done(wf, _delivery_words(send_act.params or {}) if send_act.status == PendingAction.Status.DONE
                     else f"It didn't go: {send_act.result}")
    if send_act is not None and send_act.status == PendingAction.Status.PENDING:
        to = str((send_act.params or {}).get("to") or "")
        where = f"the email {to}" if "@" in to else f"the number ending {_digits(to)[-4:]}"
        return _wait_yes("send", send_act, f"I'll send it to {where}. Shall I?")
    paid_words = f"Paid: bill {order.bill_number} for {_rs(total)}."
    if s.get("send") is None:
        phone = order.customer_phone or s.get("phone") or ""
        ending = f" on WhatsApp, number ending {_digits(phone)[-4:]}" if phone else " on WhatsApp or email"
        return _ask("send_offer", f"{paid_words} Shall I send the paid bill to {who}{ending}?", "send")
    if s.get("send") is False:
        return _done(wf, f"{paid_words} Okay, not sending it.")
    phone = order.customer_phone or s.get("phone") or ""
    email = s.get("email") or ""
    if not phone and not email:
        return _ask("send", f"What's {who}'s WhatsApp number?", "phone")
    # A new person with a number now: offer to save them as a customer first (their own yes).
    cust_act = acts.get("customer")
    # Not saved yet: nobody of that name, or the one found was someone else ("no, a different Rahul").
    unsaved = links.get("customer_status") == "not_found" or (
        links.get("customer_status") in ("one", "many") and s.get("use_customer") is False
        and not _digits(s.get("customer_pick")))
    new_person = unsaved and s.get("customer") and phone and not links.get("customer_added")
    if new_person:
        from customers.models import Customer

        known = Customer.objects.filter(phone=_phone(phone) or phone).first()
        if known is not None:  # that number is already a saved customer: nothing to add, just send
            links["customer_added"] = {"name": known.name, "phone": known.phone, "end": _digits(known.phone)[-4:]}
            new_person = False
    if new_person and cust_act is not None and cust_act.status == PendingAction.Status.PENDING:
        return _wait_yes("send", cust_act, f"Shall I save {who} as a customer?")
    if new_person and cust_act is not None and cust_act.status == PendingAction.Status.DONE:
        links["customer_added"] = {"name": s.get("customer"), "phone": phone, "end": _digits(phone)[-4:]}
    elif new_person and cust_act is None and s.get("save_customer") is not False:
        # Offered as its own 'Shall I?': a yes saves them, a no just sends the bill.
        return _do("send", "prepare_operation", {"operation_id": "customers_create",
                                                 "body": {"name": s.get("customer"), "phone": phone},
                                                 "summary": f"Add {s.get('customer')} as a customer"},
                   f"Say the number back digit by digit, then ask: 'Shall I also save {who} as a customer?' (a no "
                   "still sends the bill)")
    args = {"bill": order.bill_number, **({"email": email} if email and not phone else {"phone": phone})}
    where = f"the email {email}" if email and not phone else f"the number ending {_digits(phone)[-4:]}"
    return _do("send", "send_bill", args, f"I'll send it to {where}. Shall I?")


def _sig(d: dict) -> str:
    return "|".join(f"{k}={d[k]}" for k in sorted(d))


# ---- the other jobs --------------------------------------------------------------------------------------------------

def _needed(wf, sl) -> bool:
    """A required slot still to ask for. A bill whose amount was said in the same breath ('a bill for ABC Traders for
    ₹5,000 with GST') doesn't stop to ask what it is for: the description is only asked before the amount."""
    if wf.kind == "bill" and sl.name == "description" and wf.slots.get("amount_rupees"):
        return False
    return sl.required and not wf.slots.get(sl.name)


def _missing(wf) -> list[str]:
    return [sl.name for sl in FLOWS[wf.kind].slots if _needed(wf, sl)]


def _first_question(wf) -> tuple[str, dict] | None:
    for sl in FLOWS[wf.kind].slots:
        if _needed(wf, sl):
            return _ask("details", sl.ask, sl.name)
    return None


def _simple_next(wf, ctx, act_key: str, prepare: tuple[str, dict, str], finished: str) -> tuple[str, dict]:
    """Details → prepare → yes → done, for a job of one change (customer, expense, task)."""
    acts = _actions(wf)
    act = acts.get(act_key)
    if act is not None and act.status == PendingAction.Status.PENDING:
        return _wait_yes("confirm", act, "Shall I?")
    if act is not None and act.status == PendingAction.Status.DONE:
        return _done(wf, finished)
    if act is not None and act.status in (PendingAction.Status.CANCELLED, PendingAction.Status.FAILED) and \
            wf.links.get("redo") == _sig(wf.slots):
        return _dropped(wf, "Okay, I've dropped it." if act.status == PendingAction.Status.CANCELLED
                        else f"It didn't work: {act.result}")
    asked = _first_question(wf)
    if asked:
        return asked
    wf.links["redo"] = _sig(wf.slots)
    tool, args, then = prepare
    return _do("prepare", tool, args, then)


def _customer_next(wf, ctx):
    from customers.models import Customer

    s = wf.slots
    if s.get("phone") and not wf.links.get("dupe_checked"):
        wf.links["dupe_checked"] = True
        same = Customer.objects.filter(phone=s["phone"]).first()
        if same is not None:
            return _done(wf, f"That number is already saved as {same.name or 'a customer'}. Nothing new was added.")
    body = {k: s[k] for k in ("name", "phone", "email") if s.get(k)}
    return _simple_next(wf, ctx, "customer", ("prepare_operation", {
        "operation_id": "customers_create", "body": body, "summary": f"Add {s.get('name', '')} as a customer"},
        f"Repeat the number back digit by digit, then ask 'Shall I save {s.get('name', 'them')}?'"),
        f"{s.get('name', 'The customer')} is saved.")


def _expense_next(wf, ctx):
    from money.models import ExpenseCategory

    s = wf.slots
    body = {"amount_rupees": s.get("amount_rupees"), "kind": "bill"}
    if s.get("category"):
        cat = (ExpenseCategory.objects.filter(is_active=True, name__iexact=s["category"]).first()
               or ExpenseCategory.objects.filter(is_active=True, name__icontains=s["category"]).first())
        if cat is None:
            words = [w for w in re.split(r"\W+", s["category"].lower()) if len(w) > 3]
            cat = next((c for w in words for c in ExpenseCategory.objects.filter(is_active=True, name__icontains=w)),
                       None)
        if cat is None:  # "tea for staff": everyday words, so the category is inferred and the words kept as its note
            cat = _expense_category(s["category"])
            if cat is not None and not s.get("note"):
                body["note"] = s["category"][:160]
        if cat is not None:
            body["category"] = str(cat.id)
        else:
            wf.links["category_hint"] = "Find the category id with read money_categories_list (match the words)."
    for key in ("vendor", "paid_by"):
        if s.get(key):
            body[key] = s[key]
    words = f"{_rs(s['amount_rupees'])} for {s.get('category')}" if s.get("amount_rupees") else ""
    return _simple_next(wf, ctx, "main", ("prepare_operation", {
        "operation_id": "money_expenses_create", "body": body, "summary": f"Expense: {words}"[:200]},
        f"Say '{words}, paid today. Shall I save it?'"), f"Saved the expense: {words}.")


def _task_next(wf, ctx):
    s = wf.slots
    args = {"title": s.get("title", ""), **({"due_time": s["due_time"]} if s.get("due_time") else {})}
    return _simple_next(wf, ctx, "main", ("add_task", args, f"Say 'Add \"{s.get('title', '')}\" to today's to-do. "
                                                            "Shall I?'"), f"Added the task: {s.get('title', '')}.")


def _message_next(wf, ctx):
    from customers.models import Customer

    s, links = wf.slots, wf.links
    acts = _actions(wf)
    act = acts.get("message")
    if act is not None and act.status == PendingAction.Status.PENDING:
        return _wait_yes("confirm", act, "Shall I send it?")
    if act is not None and act.status in (PendingAction.Status.DONE, PendingAction.Status.FAILED):
        resp = (act.params or {}).get("response") or {}
        state = resp.get("status") or ("failed" if act.status == PendingAction.Status.FAILED else "sent")
        words = {"held": "It was held back, nothing was sent (that number isn't on the allow-list, or WhatsApp "
                         "isn't set up).", "failed": f"It didn't go: {act.result}", "queued": "WhatsApp has it; it "
                 "will leave the phone in a moment.", "sent": "Sent (one tick; delivery ticks come later).",
                 "delivered": "Delivered.", "read": "Delivered and read."}.get(state, act.result)
        return _done(wf, words)
    if not s.get("customer"):
        return _ask("customer", FLOWS["message"].slots[0].ask, "customer")
    if not links.get("customer_id"):
        rows = list(Customer.objects.filter(name__icontains=s["customer"]).order_by("-last_visit_at")[:5])
        if not rows:
            return _dropped(wf, f"I couldn't find {s['customer']} in your customers. Add them first, then I can "
                                "message them.")
        pick = _digits(s.get("customer_pick"))
        if len(rows) > 1 and not pick:
            ends = ", ".join(_digits(c.phone)[-4:] for c in rows[:4])
            return _ask("customer", f"I found {len(rows)} called {s['customer']}, numbers ending {ends}. Which one?",
                        "customer_pick")
        chosen = next((c for c in rows if _digits(c.phone).endswith(pick[-4:])), rows[0]) if pick else rows[0]
        links["customer_id"], links["customer_name"] = str(chosen.id), chosen.name
        links["customer_end"] = _digits(chosen.phone)[-4:]
    if not s.get("text"):
        return _ask("details", FLOWS["message"].slots[1].ask, "text")
    channel = s.get("channel") or "whatsapp"
    return _do("prepare", "read", {"operation_id": "customers_message_preview_retrieve",
                                   "path_params": {"id": links["customer_id"]},
                                   "query": {"channel": channel, "to": "1", "text": s["text"]}},
               f"Then prepare_operation customers_send_message_create (path id {links['customer_id']}, channel "
               f"{channel}, to and fingerprint from the preview, text as said). Say: 'I'll send it to "
               f"{links.get('customer_name')} on WhatsApp, number ending {links.get('customer_end')}. Shall I?'")


def _operation_next(wf, ctx):
    acts = _actions(wf)
    act = acts.get("main")
    if act is not None and act.status == PendingAction.Status.PENDING:
        return _wait_yes("confirm", act, "Shall I?")
    if act is not None and act.status == PendingAction.Status.DONE:
        return _done(wf, act.result or "Done.")
    if act is not None and act.status in (PendingAction.Status.CANCELLED, PendingAction.Status.FAILED):
        return _dropped(wf, "Okay, dropped." if act.status == PendingAction.Status.CANCELLED
                        else f"It didn't work: {act.result}")
    low = wf.goal.lower()
    hint = next((v for k, v in OPERATION_HINTS.items() if k in low), wf.goal)
    return _do("find", "find_operations", {"query": hint[:80]},
               "Then read for any id by name, prepare_operation with what they said, and ask 'Shall I?'. Ask one short "
               "question only for a required input that is missing.")


NEXT = {"bill": _bill_next, "customer": _customer_next, "expense": _expense_next, "task": _task_next,
        "message": _message_next, "operation": _operation_next}


def _view(wf, nxt: dict) -> dict:
    flow = FLOWS[wf.kind]
    out = {"workflow": {"id": str(wf.id), "kind": wf.kind, "title": flow.title, "goal": wf.goal, "status": wf.status,
                        "step": wf.step, "steps": [st for st in flow.steps if st != "done"],
                        "have": {k: v for k, v in wf.slots.items() if k not in ("items",)},
                        "missing": _missing(wf) if wf.kind != "bill" or not wf.slots.get("items") else [],
                        "done_steps": wf.done_steps[-8:]},
           "next": nxt}
    if wf.links.get("order"):
        out["workflow"]["bill_id"] = wf.links["order"]
    if wf.links.get("category_hint"):
        out["note"] = wf.links["category_hint"]
    return out


def advance(wf, ctx=None) -> dict:
    """Work out where the job is from the real records and what comes next; save it."""
    if wf.status == FocusWorkflow.Status.PAUSED:
        return _view(wf, {"say": "This job is paused. Say 'resume' to carry on.", "paused_at": wf.step})
    before = wf.step
    step, nxt = NEXT[wf.kind](wf, ctx or {})
    steps = FLOWS[wf.kind].steps
    if before and before != step and before in steps and step in steps and before not in wf.done_steps \
            and steps.index(step) > steps.index(before):
        wf.done_steps = [*wf.done_steps, before]
    wf.step = step
    if wf.status in (FocusWorkflow.Status.DONE, FocusWorkflow.Status.CANCELLED):
        wf.links["final"] = nxt  # asked again a moment later ("did it go?"), the same answer comes back
    wf.save()
    return _view(wf, nxt)


def _just_finished(membership) -> FocusWorkflow | None:
    return (FocusWorkflow.objects.filter(membership=membership, status__in=[FocusWorkflow.Status.DONE,
                                                                            FocusWorkflow.Status.CANCELLED],
                                         updated_at__gte=timezone.now() - timedelta(minutes=10))
            .order_by("-updated_at").first())


# ---- the tools -----------------------------------------------------------------------------------------------------

SLOTS_HELP = ("Details already given, by name: customer (a person or company the bill is for), description (what "
              "it's for), amount_rupees, gst (add | included | none), items ([{name, qty}] for menu items), table, "
              "payment_method (upi | cash | card | udhaar), send (true/false), phone, email, use_customer "
              "(true/false), customer_pick (last digits), save_customer (true/false); name, phone (customer); text, "
              "channel (message); category, vendor, paid_by (expense); title, due_time (task).")

TOOLS = [
    {"name": "workflow_start",
     "description": "Start a job of several steps the person asked for: a bill for a customer or an amount (through "
                    "payment and sending), adding a customer, messaging a customer, recording an expense, adding a "
                    "task, or anything else of several steps (shifts, leave, purchases). Pass every detail they "
                    "already said in slots. Returns next: the one question to ask, or the tool to run with its args. "
                    "Not for a quick question or a one-step read.",
     "input_schema": {"type": "object", "properties": {
         "goal": {"type": "string", "description": "What they want, in their words"},
         "kind": {"type": "string", "enum": list(FLOWS)},
         "slots": {"type": "object", "description": SLOTS_HELP}}, "required": ["goal"]}},
    {"name": "workflow_update",
     "description": "The person answered a question or changed something in the job under way ('website "
                    "maintenance', '₹5,000', 'no GST', 'UPI', 'actually make it ₹6,000', 'yes send it'): pass the "
                    "new details in slots (a change replaces the old value). Returns next. Also call it after you "
                    "ran the step it gave you, to get the step after.",
     "input_schema": {"type": "object", "properties": {
         "slots": {"type": "object", "description": SLOTS_HELP},
         "change": {"type": "string", "description": "A change in their words, if it isn't a clear slot"}}}},
    {"name": "workflow_control",
     "description": "The job under way: status (where it is, what's next, e.g. after a reconnect or 'where were "
                    "we?'), pause ('hold on', 'later'), resume ('carry on'), cancel ('forget it', 'cancel the "
                    "whole thing': also cancel any action still waiting with cancel_action), or step_done to record "
                    "a step you ran.",
     "input_schema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["status", "pause", "resume", "cancel", "step_done"]},
         "reason": {"type": "string", "description": "Why it was cancelled, or what the step did"}},
         "required": ["action"]}},
]
NAMES = {t["name"] for t in TOOLS}


def _change_slots(kind: str, text: str) -> dict:
    """'Actually make it ₹6,000', 'change GST to included', 'by cash instead' → slots."""
    out: dict = {}
    low = (text or "").lower()
    amount = _rupees(low) if re.search(r"\d", low) else None
    if amount and kind in ("bill", "expense"):
        out["amount_rupees"] = amount
    if "gst" in low and kind == "bill":
        out["gst"] = _gst(low)
    if kind == "bill" and _method(low) and re.search(r"\b(upi|qr|cash|card|udhaar)\b", low):
        out["payment_method"] = _method(low)
    return {k: v for k, v in out.items() if v}


def run(name: str, args: dict, *, membership, perms=frozenset(), location_ids=None) -> dict:
    args = args or {}
    ctx = {"perms": perms, "location_ids": location_ids}
    wf = active(membership)
    if name == "workflow_start":
        kind = kind_of(str(args.get("goal") or ""), str(args.get("kind") or ""))
        if wf is not None:
            if wf.kind == kind and wf.status == FocusWorkflow.Status.ACTIVE and wf.step not in ("done",) and \
                    wf.updated_at > timezone.now() - timedelta(minutes=3) and not wf.links.get("order"):
                # Asked again for the same job a moment later: carry on with it, with any new details.
                wf.slots = {**wf.slots, **_clean(kind, args.get("slots") or {})}
                return advance(wf, ctx)
            wf.status, wf.note = FocusWorkflow.Status.CANCELLED, "Replaced by a new job."
            wf.save(update_fields=["status", "note", "updated_at"])
        goal = " ".join(str(args.get("goal") or "").split())[:200]
        slots = {**_clean(kind, _from_goal(kind, goal)), **_clean(kind, args.get("slots") or {})}
        wf = FocusWorkflow.objects.create(membership=membership, kind=kind, goal=goal, slots=slots)
        return advance(wf, ctx)
    if wf is None:
        last = _just_finished(membership)
        if last is not None:  # it finished a moment ago (its last yes ended it): say how it ended
            out = _view(last, last.links.get("final") or {"say": last.note or "That job is finished."})
            out["note"] = "This job is already finished; nothing more to do for it."
            return out
        return {"workflow": None, "note": "No job is under way. If they want one, call workflow_start."}
    if name == "workflow_update":
        new = {**_change_slots(wf.kind, str(args.get("change") or "")), **_clean(wf.kind, args.get("slots") or {})}
        wf.slots = {**wf.slots, **new}
        if wf.status == FocusWorkflow.Status.PAUSED:
            wf.status = FocusWorkflow.Status.ACTIVE
        return advance(wf, ctx)
    action = str(args.get("action") or "status")
    if action == "pause":
        wf.status = FocusWorkflow.Status.PAUSED
        wf.save(update_fields=["status", "updated_at"])
        return {**_view(wf, {"say": "Paused. Say 'carry on' when you're ready."})}
    if action == "resume":
        wf.status = FocusWorkflow.Status.ACTIVE
        wf.save(update_fields=["status", "updated_at"])
        return advance(wf, ctx)
    if action == "cancel":
        waiting = [str(a.id) for a in _actions(wf).values() if a.status == PendingAction.Status.PENDING]
        wf.status, wf.note = FocusWorkflow.Status.CANCELLED, str(args.get("reason") or "Cancelled")[:300]
        wf.save(update_fields=["status", "note", "updated_at"])
        out = _view(wf, {"say": "Okay, cancelled."})
        if waiting:
            out["next"]["do"] = [{"tool": "cancel_action", "args": {"action_id": a}} for a in sorted(set(waiting))]
        if wf.links.get("order"):
            out["note"] = ("A bill was already saved for this job and stays open. Ask if they want it voided "
                           "(orders_void_create).")
        return out
    if action == "step_done":
        wf.done_steps = [*wf.done_steps, (str(args.get("reason") or wf.step) or "step")[:60]]
    return advance(wf, ctx)


INSTRUCTIONS = (
    "\n\nGuided jobs (workflow tools); these come before the billing steps above. As soon as the person asks for a "
    "job of several steps (a bill for a customer or an amount, even with only a name: 'create a bill for Rahul'; "
    "adding a customer, messaging one, an expense, a task, a shift, leave, a purchase), call workflow_start FIRST, "
    "before asking or looking anything up, with every detail already said in slots; if they said it all in one "
    "sentence, nothing is asked again. A bill of menu items for a table ('two cappuccinos for table 4') is simple: "
    "create_bill directly. Each workflow result has "
    "next: 'ask' is the one question to ask now (ask only that, in one short sentence); 'do' is the tool (or tools, "
    "in order) to run now with exactly those args, then say then_say; 'waiting_for_yes' means a 'Shall I?' is "
    "waiting: on a clear yes call on_yes, on no call on_no; 'wait' means wait (a UPI QR is paying); 'say' is what "
    "to tell them. When they answer or change something ('make it ₹6,000', 'actually no GST', 'by cash instead'), "
    "call workflow_update with the new slots: it updates the bill or draft and carries on from the right step, never "
    "from the start. A detail given early ('UPI' while the bill still waits for its yes) also goes in "
    "workflow_update, and then you ask what next says. A confirm_action or cancel_action result that carries "
    "workflow_next gives the job's next step: go straight on with it. After a step's tool succeeds, call workflow_update (no slots) to get the next step and go "
    "straight on: bill ready → confirm → how to pay → QR → paid → offer to send → the number → send → what really "
    "happened → 'Anything else?'. These questions belong to the job and are never reminders. 'Hold on' or 'later' "
    "is workflow_control pause; 'carry on' resume; 'forget it' or 'cancel all of it' cancel (and cancel_action what "
    "waits). After a reconnect, or 'where were we?', call workflow_control status and pick up from next. The "
    "manager never skips a yes: every change still goes through its 'Shall I?' and confirm_action, and UPI is paid "
    "only when the bank confirms. A quick question or a single read needs no workflow.")
