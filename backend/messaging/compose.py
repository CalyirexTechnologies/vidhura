"""One message to one customer, put together the same way for the screen and for Vidhura: a template (or the
person's own words) with {placeholders} filled from the customer's record, the exact number or email it goes to,
the bill to attach, and every reason it might not go (a number that isn't theirs, no consent for an offer, not on the
allow-list, email or WhatsApp not set up). Nothing here sends anything: messaging.outbox does."""

from __future__ import annotations

import hashlib
import re
import uuid

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import CustomerMessage, MessageTemplate

# What a template can use. Unknown names are refused when a template is saved.
PLACEHOLDERS = {
    "name": "First name (or 'there')",
    "full_name": "Full name",
    "business": "Your business name",
    "outlet": "The customer's outlet",
    "amount_due": "Udhaar the customer owes now, e.g. ₹1,250",
    "last_bill": "Their latest bill: number, amount and date",
    "bill_link": "Link to their latest (or attached) bill",
    "points": "Loyalty points balance",
    "date": "Today's date",
}
_PH = re.compile(r"\{([a-zA-Z_]+)\}")
BILL_WORDS = {"last_bill", "bill_link"}
MAX_TEXT = 4000

DEFAULTS = [
    {"key": "payment_reminder", "name": "Payment reminder", "channel": "both", "purpose": "transactional",
     "subject": "Payment reminder from {business}",
     "body": "Hi {name}, this is a gentle reminder from {business}: {amount_due} is due on your account. You can pay "
             "at the counter or by UPI. Thank you!"},
    {"key": "thank_you_bill", "name": "Thank you and bill", "channel": "both", "purpose": "transactional",
     "attach_bill": True, "subject": "Your bill from {business}",
     "body": "Hi {name}, thank you for visiting {business}. Your {last_bill} is attached. We hope to see you again "
             "soon!"},
    {"key": "appointment_reminder", "name": "Appointment reminder", "channel": "both", "purpose": "transactional",
     "subject": "Your appointment at {business}",
     "body": "Hi {name}, a reminder of your upcoming appointment at {business}, {outlet}. Reply to this message if "
             "you need to change the time."},
    {"key": "offer", "name": "Special offer", "channel": "both", "purpose": "promotional",
     "subject": "A special offer from {business}",
     "body": "Hi {name}, a special offer for you at {business} this week. Show this message at the counter to claim "
             "it. Reply STOP if you don't want offers."},
]

# The ready-made bill words, old and new: on WhatsApp they become the bill's own short caption (messaging.billcard)
# and the old one (with its long link) is never sent again. Words the owner wrote themselves are kept as they are.
OLD_BILL_BODY = ("Hi {name}, thank you for visiting {business}. Your {last_bill} is attached. You can also see it here: "
                 "{bill_link}")
STOCK_BILL_BODIES = {OLD_BILL_BODY, DEFAULTS[1]["body"]}

ORDINALS = {"first": 1, "1st": 1, "main": 1, "primary": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
            "fourth": 4, "4th": 4}


def wa_frame(text: str, business: str = "") -> str:
    """The WhatsApp frame around a message: the business's name in WhatsApp bold on its own line, then the words
    exactly as written (never changed). Already framed (the bill's caption) stays as it is."""
    text = (text or "").strip()
    if not business:
        from core.context import current_tenant_id
        from tenancy.models import Tenant

        tenant = Tenant.objects.filter(id=current_tenant_id()).first()
        business = tenant.name if tenant else ""
    if not text or not business or text.startswith(f"*{business}*"):
        return text
    return f"*{business}*\n\n{text}"


def ensure_defaults(membership=None) -> None:
    """The ready-made templates, added once per business (one the owner removed is not added back)."""
    have_keys = set(MessageTemplate.objects.exclude(key="").values_list("key", flat=True))
    have_names = {n.lower() for n in MessageTemplate.objects.values_list("name", flat=True)}
    for d in DEFAULTS:
        if d["key"] in have_keys or d["name"].lower() in have_names:
            continue
        MessageTemplate.objects.create(created_by=membership, **d)


def unknown_placeholders(*texts: str) -> list[str]:
    return sorted({m for t in texts for m in _PH.findall(t or "") if m not in PLACEHOLDERS})


def used_placeholders(*texts: str) -> set[str]:
    return {m for t in texts for m in _PH.findall(t or "") if m in PLACEHOLDERS}


def find_template(ref) -> MessageTemplate | None:
    """A template by id, key (payment_reminder) or name (any case)."""
    ref = str(ref or "").strip()
    if not ref:
        return None
    qs = MessageTemplate.objects.filter(is_active=True)
    try:
        return qs.filter(id=uuid.UUID(ref)).first()
    except ValueError:
        pass
    key = ref.lower().replace(" ", "_").replace("-", "_")
    return (qs.filter(key=key).first() or qs.filter(name__iexact=ref).first()
            or qs.filter(name__icontains=ref).order_by("name").first())


def money(paise: int) -> str:
    rupees = paise / 100
    return f"₹{rupees:,.2f}".replace(".00", "") if paise % 100 else f"₹{rupees:,.0f}"


def _paid_bills(customer):
    from sales.models import Order

    return Order.objects.filter(customer=customer, status=Order.Status.PAID).order_by("-paid_at")


def resolve_bill(customer, ref):
    """'last' (their latest paid bill), a bill's id or its number: only ever one of this customer's own bills."""
    ref = str(ref or "").strip()
    if not ref:
        return None
    bills = _paid_bills(customer)
    if ref.lower() in ("last", "latest", "recent"):
        found = bills.first()
        if found is None:
            raise ValidationError({"bill": f"{customer.name or 'This customer'} has no paid bill yet."})
        return found
    try:
        found = bills.filter(id=uuid.UUID(ref)).first()
    except ValueError:
        found = bills.filter(bill_number__iexact=ref).first() or bills.filter(bill_number__iendswith=ref).first()
    if found is None:
        raise ValidationError({"bill": f"That bill isn't one of {customer.name or 'this customer'}'s paid bills."})
    return found


def _bill_link(order) -> str:
    """The digital bill's link, only when WEB_URL is public: a LAN or dev address never goes in a message."""
    from sales.services import bill_link

    from .billcard import public_base

    return bill_link(order) if public_base() else ""


def bill_label(order) -> str:
    when = timezone.localtime(order.paid_at).strftime("%d %b %Y").lstrip("0") if order.paid_at else ""
    return f"bill {order.bill_number} for {money(order.total_paise)}" + (f" on {when}" if when else "")


def values(customer, bill=None) -> dict:
    from core.context import current_tenant_id
    from loyalty.services import balance
    from tenancy.models import Location, Tenant

    last = bill or _paid_bills(customer).first()
    outlet = customer.home_location or Location.objects.filter(is_active=True).order_by("created_at").first()
    first = (customer.name or "").split(" ")[0] or "there"
    return {
        "name": first,
        "full_name": customer.name or first,
        "business": Tenant.objects.get(id=current_tenant_id()).name,
        "outlet": outlet.name if outlet else "",
        "amount_due": money(max(customer.khata_balance_paise, 0)),
        "last_bill": bill_label(last) if last else "",
        "bill_link": _bill_link(last) if last else "",
        "points": f"{balance(customer):,}",
        "date": timezone.localdate().strftime("%d %b %Y").lstrip("0"),
    }


def render(text: str, vals: dict) -> str:
    return _PH.sub(lambda m: str(vals[m.group(1)]) if m.group(1) in vals else m.group(0), text or "")


def _pretty(e164: str) -> str:
    from customers.services import pretty_phone

    return pretty_phone(e164)


def _pick_number(customer, to: str, numbers: list[dict]) -> tuple[str, str]:
    """(the number, a problem). `to` may be the number itself or its place: 1, 2, first, second, main."""
    from core.validators import normalize_phone

    raw = (to or "").strip()
    word = raw.lower().replace(" number", "").replace(" one", "").strip()
    place = ORDINALS.get(word) or (int(word) if word.isdigit() and len(word) <= 2 else None)
    if place is not None:
        if 1 <= place <= len(numbers):
            return numbers[place - 1]["phone"], ""
        return "", f"{customer.name or 'This customer'} has only {len(numbers)} number(s)."
    tail = "".join(ch for ch in word if ch.isdigit())
    if word.replace("ending", "").replace("in", "").strip().isdigit() and 3 <= len(tail) <= 6:
        # "the one ending 3210": only when exactly one of their numbers ends that way
        hits = [n["phone"] for n in numbers if n["phone"].endswith(tail)]
        if len(hits) == 1:
            return hits[0], ""
        return "", (f"None of {customer.name or 'this customer'}'s numbers ends in {tail}." if not hits
                    else f"More than one number ends in {tail}: say the whole number.")
    try:
        e164 = normalize_phone(raw)
    except Exception:  # noqa: BLE001
        return "", f"{raw} isn't a valid phone number."
    if e164 not in {n["phone"] for n in numbers}:
        # Never a number that isn't this customer's: a message must not reach the wrong person.
        return "", f"{_pretty(e164)} isn't one of {customer.name or 'this customer'}'s numbers."
    return e164, ""


def fingerprint(channel: str, to: str, subject: str, text: str, bill_id: str) -> str:
    return hashlib.sha256(f"{channel}|{to}|{subject}|{text}|{bill_id}".encode()).hexdigest()[:12]


def _template_out(t: MessageTemplate) -> dict:
    return {"id": str(t.id), "name": t.name, "channel": t.channel, "purpose": t.purpose, "key": t.key,
            "attach_bill": t.attach_bill}


def compose(customer, *, channel: str, to: str = "", template=None, text: str | None = None,
            subject: str | None = None, bill=None, purpose: str = "") -> dict:
    """The message exactly as it would go, and whether it can. `blocked` says why not, in plain words."""
    from customers.services import numbers as numbers_of

    from . import email as mail
    from . import wpp

    if channel not in ("whatsapp", "email"):
        raise ValidationError({"channel": "Choose whatsapp or email."})
    ensure_defaults()
    warnings: list[str] = []
    blocked = ""
    who = customer.name or _pretty(customer.phone)

    tpl = template if isinstance(template, MessageTemplate) else find_template(template)
    if template and tpl is None:
        raise ValidationError({"template": f"There's no template called '{template}'."})
    if tpl is not None and tpl.channel not in (channel, "both"):
        raise ValidationError({"template": f"'{tpl.name}' is for {tpl.channel} only."})
    purpose = tpl.purpose if tpl else (purpose if purpose in MessageTemplate.Purpose.values else "transactional")

    no_bill = str(bill or "").strip().lower() == "none"  # "none": no attachment, even if the template has one
    order = resolve_bill(customer, bill) if bill and not no_bill else None
    if order is None and not no_bill and tpl is not None and tpl.attach_bill:
        order = _paid_bills(customer).first()
    body = text if text is not None and str(text).strip() else (tpl.body if tpl else "")
    stock_bill = body.strip() in STOCK_BILL_BODIES
    if stock_bill:
        body = DEFAULTS[1]["body"]  # never the old words with the long link
    subj = subject if subject is not None and str(subject).strip() else (tpl.subject if tpl else "")
    if channel == "email" and not subj.strip():
        subj = "A message from {business}"
    needs = used_placeholders(body, subj)
    vals = values(customer, order)
    if needs & BILL_WORDS and not vals["last_bill"]:
        blocked = f"This message needs a bill, and {who} has no paid bill yet."
    if "amount_due" in needs and customer.khata_balance_paise <= 0:
        warnings.append(f"{who} owes nothing right now, so the amount due will read ₹0.")
    unknown = unknown_placeholders(body, subj)
    if unknown:
        warnings.append("Not filled in: " + ", ".join("{" + u + "}" for u in unknown) + ".")
    final = render(body, vals).strip()
    if stock_bill and channel == "whatsapp" and order is not None:
        from .billcard import caption

        final = caption(order, customer, business=vals["business"])  # goes with the picture of the bill
    elif channel == "whatsapp":
        final = wa_frame(final, vals["business"])
    if "bill_link" in needs and not vals["bill_link"] and vals["last_bill"]:
        warnings.append("The bill link is left out: this app's web address isn't public yet, so customers couldn't "
                        "open it. The bill itself is attached.")
    final_subject = render(subj, vals).strip()[:200] if channel == "email" else ""
    if not final and not blocked:
        blocked = "Write a message or choose a template."
    if final.endswith("…") and not blocked:
        blocked = "The message looks cut short (it ends with …). Use the template, or say the whole message."
    if len(final) > MAX_TEXT:
        blocked = blocked or f"The message is too long ({len(final)} characters; {MAX_TEXT} at most)."

    choices: list[dict] = []
    chosen, to_label, needs_choice = "", "", False
    if channel == "whatsapp":
        numbers = numbers_of(customer)
        choices = [{"to": n["phone"], "label": n["label"], "position": n["position"], "primary": n["primary"],
                    "allowed": wpp._allowed(n["phone"])} for n in numbers]
        if to:
            chosen, problem = _pick_number(customer, to, numbers)
            if problem:
                raise ValidationError({"to": problem})
        elif len(numbers) == 1:
            chosen = numbers[0]["phone"]
        else:
            needs_choice = True
            blocked = blocked or (f"{who} has {len(numbers)} numbers: "
                                  + " or ".join(_pretty(n["phone"]) for n in numbers) + ". Choose one.")
        if chosen:
            spot = next(n for n in numbers if n["phone"] == chosen)
            to_label = "main number" if spot["primary"] else f"number {spot['position']}"
            if not wpp._allowed(chosen):
                warnings.append(f"{_pretty(chosen)} isn't on the safety allow-list (WHATSAPP_ALLOW_ONLY): the message "
                                "will be held back, not sent.")
        if not wpp.enabled():
            warnings.append("WhatsApp from your own number isn't set up, so the message will be held back. Link it in "
                            "Settings → WhatsApp.")
            via = "Not set up"
        else:
            s = wpp.status()
            if s.get("state") == "connected":
                via = f"WhatsApp from {_pretty('+' + str(s.get('phone') or '').lstrip('+'))}"
            else:
                via = "WhatsApp (not linked right now)"
                warnings.append(f"WhatsApp isn't linked right now ({s.get('state')}), so sending will fail until it "
                                "is linked again in Settings → WhatsApp.")
    else:
        saved = (customer.email or "").strip().lower()
        choices = [{"to": saved, "label": "email", "position": 1, "primary": True, "allowed": True}] if saved else []
        if not saved:
            blocked = blocked or f"No email address is saved for {who}. Add one on their record first."
        elif to and to.strip().lower() != saved:
            raise ValidationError({"to": f"{to} isn't {who}'s email address."})
        else:
            chosen, to_label = saved, "email"
        if mail.ready():
            via = f"Email from {mail.from_address()}"
        else:
            via = "Not set up"
            warnings.append("Email isn't set up yet (no SMTP_USER and SMTP_PASSWORD), so the message will be held "
                            "back, not sent.")

    if purpose == "promotional" and customer.marketing_opt_in is not True:
        if customer.marketing_opt_in is False:
            blocked = blocked or (f"{who} said no to offers, so a promotional message can't be sent. Bills, receipts "
                                  "and reminders are fine.")
        else:
            blocked = blocked or (f"{who} hasn't agreed to get offers yet, so a promotional message can't be sent. "
                                  "If they have agreed, note it on their record (offers: yes) and send again. Bills, "
                                  "receipts and reminders are fine.")

    attachments = []
    if order is not None:
        attachments.append({"kind": "bill", "order": str(order.id), "bill_number": order.bill_number,
                            "label": bill_label(order)[0].upper() + bill_label(order)[1:],
                            "file": f"Bill-{order.bill_number.replace('/', '-')}.pdf", "link": _bill_link(order)})

    # The keys a voice read keeps come first (it keeps about a dozen).
    out = {
        "next": "",
        "can_send": not blocked,
        "blocked": blocked,
        "needs_choice": needs_choice,
        "to": chosen,
        "to_label": to_label,
        "choices": choices,
        "channel": channel,
        "text": final,
        "warnings": warnings,
        "template": _template_out(tpl) if tpl else None,
        "attachments": attachments,
        "subject": final_subject,
        "sends_via": via,
        "purpose": purpose,
        "customer": {"id": str(customer.id), "name": customer.name},
        # The bill link is signed with the time, so it changes every second: the fingerprint holds it still.
        "fingerprint": fingerprint(channel, chosen, render(subj, {**vals, "bill_link": "<bill>"}) if channel == "email" else "",
                                   render(body, {**vals, "bill_link": "<bill>"}).strip(),
                                   attachments[0]["order"] if attachments else ""),
        "templates": [_template_out(t) for t in MessageTemplate.objects.filter(is_active=True,
                                                                            channel__in=[channel, "both"])],
    }
    if needs_choice:
        out["next"] = "Ask which number to use: " + ", ".join(
            f"the {['first', 'second', 'third', 'fourth'][min(c['position'], 4) - 1]} ({_pretty(c['to'])})"
            for c in choices) + ". Then preview again with to set to it."
    elif blocked:
        out["next"] = "Say why it can't be sent, in one short sentence."
    else:
        out["next"] = ("Show it and ask 'Shall I send it?'. On a yes, prepare customers_send_message_create with the "
                       "same channel, to, template and bill (never the text from here).")
    return out


def recent_duplicate(customer, channel: str, to: str, body: str):
    """The same words to the same number in the last two minutes (a double tap, or the screen and voice both)."""
    from datetime import timedelta

    return CustomerMessage.objects.filter(
        customer=customer, channel=channel, to=to, body=body, created_at__gte=timezone.now() - timedelta(minutes=2),
        status__in=[CustomerMessage.Status.QUEUED, CustomerMessage.Status.SENT, CustomerMessage.Status.DELIVERED,
                    CustomerMessage.Status.READ]).first()
