"""Sending one message to one customer, exactly as composed, and keeping what really happened.

WhatsApp goes from the business's own number through the local bridge (WPPConnect); its ack levels become queued,
sent, delivered, read or failed, refreshed from the bridge. Email goes over SMTP, which only says the mail server
accepted it: delivery and bounces are not reported back over SMTP. A message stopped by the allow-list or because a
channel isn't set up is "held" and one that was tried and refused is "failed"; neither is ever shown as sent."""

from __future__ import annotations

import base64
import logging
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record

from . import compose
from .models import CustomerMessage

log = logging.getLogger("messaging.outbox")

REFRESH_EVERY = timedelta(seconds=5)
TRACK_FOR = timedelta(days=7)


class Changed(ValidationError):
    status_code = 409


OVERRIDE_ROLES = ("owner", "admin")


def may_override(membership) -> bool:
    """Only the owner (or an admin) may send a WhatsApp outside the test allow-list, after saying yes to it."""
    role = getattr(membership, "role", None) if membership is not None else None
    return getattr(role, "key", "") in OVERRIDE_ROLES


def check_override(membership) -> None:
    if not may_override(membership):
        raise PermissionDenied("Only the owner can send outside the allow-list")


def held_by_allowlist(msg: CustomerMessage) -> bool:
    """Held back only because the number isn't on the WhatsApp allow-list (so the owner may say 'send anyway')."""
    return (msg.channel == CustomerMessage.Channel.WHATSAPP and msg.status == CustomerMessage.Status.HELD
            and "allow-list" in (msg.error or ""))


def override_note(msg: CustomerMessage) -> str:
    from customers.services import pretty_phone

    return (f"Held back: {pretty_phone(msg.to)} isn't on your WhatsApp allow-list. Say 'send anyway' (or tap Send "
            "anyway) to send it.")


def send(customer, *, channel: str, to: str, template=None, text: str | None = None, subject: str | None = None,
         bill=None, purpose: str = "", fingerprint: str = "", membership=None,
         allow_unlisted: bool = False) -> CustomerMessage:
    """Compose it again here (the same rules as the preview), refuse anything that isn't allowed, then send.
    allow_unlisted (owner or admin only, after they said yes) skips the WhatsApp allow-list and nothing else: consent
    for offers, the duplicate guard and the fingerprint still apply."""
    if allow_unlisted:
        check_override(membership)
    if not (to or "").strip():
        raise ValidationError({"to": "Say which number or email to send it to."})
    draft = compose.compose(customer, channel=channel, to=to, template=template, text=text, subject=subject,
                            bill=bill, purpose=purpose)
    if draft["blocked"]:
        raise ValidationError({"detail": draft["blocked"]})
    if fingerprint and fingerprint != draft["fingerprint"]:
        raise Changed({"detail": "The message changed since the preview (for example the amount due). Look at it "
                                 "again before sending."})
    dupe = compose.recent_duplicate(customer, channel, draft["to"], draft["text"])
    if dupe is not None:
        raise Changed({"detail": f"This exact message went to {draft['to']} less than two minutes ago. It wasn't "
                                 "sent again."})
    tpl = compose.find_template(draft["template"]["id"]) if draft["template"] else None
    msg = CustomerMessage(customer=customer, channel=channel, to=draft["to"], template=tpl,
                          template_name=tpl.name if tpl else "", subject=draft["subject"], body=draft["text"],
                          attachments=draft["attachments"], sent_by=membership, status=CustomerMessage.Status.QUEUED)
    pdf = image = order = None
    if draft["attachments"]:
        from sales.models import Order

        from .pdf import bill_pdf

        order = Order.objects.get(id=draft["attachments"][0]["order"])
        # The bill as its own styled card (a picture shows inline on WhatsApp and inside the email); the PDF only
        # when the picture can't be made, so the send never waits on it.
        from . import billcard

        png = billcard.image(order)
        if png:
            image = (draft["attachments"][0]["file"].removesuffix(".pdf") + ".png", png)
            if channel == "whatsapp":
                msg.attachments = [{**draft["attachments"][0], "file": image[0], "format": "image"}]
        if image is None:  # the picture couldn't be made: the PDF instead
            pdf = (draft["attachments"][0]["file"], bill_pdf(order))
    promotional = draft["purpose"] == "promotional"
    from . import wpp

    override = channel == "whatsapp" and allow_unlisted and not wpp._allowed(draft["to"])
    if channel == "whatsapp":
        _whatsapp(msg, pdf, promotional, image=image, allow_unlisted=override)
        msg.allowlist_override = override and msg.status != CustomerMessage.Status.HELD
    else:
        stock = tpl is not None and tpl.key == "thank_you_bill" and tpl.body.strip() in compose.STOCK_BILL_BODIES
        _email(msg, pdf, promotional, image=image, order=order, words="" if stock else msg.body)
    msg.save()
    if override:
        from core.validators import mask_phone

        record("whatsapp.allowlist_override", entity=customer,
               summary=f"Sent outside the allow-list to {mask_phone(msg.to)} (owner confirmed)",
               after={"message": str(msg.id), "status": msg.status, "to": mask_phone(msg.to)})
    who = customer.name or customer.phone
    what = {"held": "held back", "failed": "failed"}.get(msg.status, "sent")
    record(f"customer.message_{'sent' if what == 'sent' else msg.status}", entity=customer,
           summary=f"{msg.get_channel_display()} to {who} ({msg.to}) {what}"
                   + (f": {msg.error}" if msg.error else "") + (f" [{msg.template_name}]" if msg.template_name else ""),
           after={"message": str(msg.id), "status": msg.status, "to": msg.to})
    return msg


def bill_customer(order):
    """The customer a paid bill belongs to: only they can be sent it."""
    if order.status != "paid":
        raise ValidationError({"order": "Only a paid bill can be sent."})
    if not order.customer_id:
        raise ValidationError({"order": f"Bill {order.bill_number} has no customer yet. Add their number to the bill "
                                        "first, then send it."})
    return order.customer


def bill_template():
    """The ready-made 'Thank you and bill' template, or None when the business removed it."""
    return compose.find_template("thank_you_bill")


def preview_bill(order, *, channel: str, to: str = "", template=None) -> dict:
    customer = bill_customer(order)
    tpl = template or bill_template()
    return compose.compose(customer, channel=channel, to=to, template=tpl,
                           text=None if tpl else _BILL_TEXT, bill=str(order.id))


def send_bill(order, *, channel: str, to: str, template=None, fingerprint: str = "", membership=None,
              allow_unlisted: bool = False) -> CustomerMessage:
    """A paid bill to the customer on it, on WhatsApp (a picture of the bill with a short caption) or by email (the
    bill in the mail, with the receipt as a PDF), logged and tracked like every other message to a customer."""
    customer = bill_customer(order)
    tpl = template or bill_template()
    return send(customer, channel=channel, to=to, template=tpl, text=None if tpl else _BILL_TEXT, bill=str(order.id),
                fingerprint=fingerprint, membership=membership, allow_unlisted=allow_unlisted)


_BILL_TEXT = "Hi {name}, thank you for visiting {business}. Your {last_bill} is attached. You can also see it here: {bill_link}"


def _whatsapp(msg: CustomerMessage, pdf, promotional: bool, *, image=None, allow_unlisted: bool = False) -> None:
    from . import wpp

    msg.provider = "wppconnect"
    if not wpp.enabled():
        msg.status, msg.error = CustomerMessage.Status.HELD, ("WhatsApp from your own number isn't set up. Link it in "
                                                              "Settings → WhatsApp.")
        return
    file = None
    if image:
        file = (image[0], "data:image/png;base64," + base64.b64encode(image[1]).decode())
    elif pdf:
        file = (pdf[0], "data:application/pdf;base64," + base64.b64encode(pdf[1]).decode())
    try:
        out = wpp.send_message(msg.to, msg.body, file=file, module="customers",
                               feature="whatsapp.marketing" if promotional else "whatsapp.utility",
                               allow_unlisted=allow_unlisted)
    except wpp.BridgeDown as exc:
        reason = str(exc)
        held = reason.startswith("held back")
        msg.status = CustomerMessage.Status.HELD if held else CustomerMessage.Status.FAILED
        msg.error = (reason[0].upper() + reason[1:])[:300]
        return
    msg.provider_id, msg.ack = out["id"], out["ack"]
    now = timezone.now()
    msg.sent_at = msg.status_checked_at = now
    # The bridge took it. What WhatsApp itself says (its ack) decides how far it got; no ack yet means queued.
    msg.status = wpp.ack_status(out["ack"]) or CustomerMessage.Status.QUEUED
    _stamp(msg, now)
    if msg.status == CustomerMessage.Status.FAILED:
        msg.error = f"WhatsApp refused it (ack {out['ack']})."


def _email(msg: CustomerMessage, pdf, promotional: bool, *, image=None, order=None, words: str = "") -> None:
    from email.utils import make_msgid

    from core.context import current_tenant_id
    from tenancy.models import Tenant

    from . import email as mail

    msg.provider = "smtp"
    if not mail.ready():
        msg.status, msg.error = CustomerMessage.Status.HELD, ("Email isn't set up yet: SMTP_USER and SMTP_PASSWORD "
                                                              "are missing, so nothing was sent.")
        return
    business = Tenant.objects.get(id=current_tenant_id()).name
    domain = (mail.from_address().rsplit("@", 1)[-1] or "vidhura.local").strip()
    message_id = make_msgid(domain=domain)
    text = msg.body
    if order is not None:  # the bill in the mail itself, in the shared design; its picture (or PDF) attached
        from . import billmail

        _, html, text = billmail.build(order, words, business=business)
    else:
        html = mail.layout(business, msg.subject or business, mail.paragraphs(msg.body))
    files = [(image[0], image[1], "image/png")] if image else [(pdf[0], pdf[1], "application/pdf")] if pdf else None
    try:
        mail.send(msg.to, msg.subject, text, html, module="customers", from_name=business,
                  feature="email.marketing" if promotional else "email.transactional",
                  attachments=files, headers={"Message-ID": message_id})
    except mail.EmailFailed as exc:
        msg.status, msg.error = CustomerMessage.Status.FAILED, (str(exc) or "The mail server refused it.")[:300]
        return
    # SMTP's yes means the mail server accepted it, nothing more: delivery isn't reported back.
    msg.status, msg.provider_id, msg.sent_at = CustomerMessage.Status.SENT, message_id, timezone.now()


def _stamp(msg: CustomerMessage, now) -> None:
    if msg.status in (CustomerMessage.Status.DELIVERED, CustomerMessage.Status.READ) and not msg.delivered_at:
        msg.delivered_at = now
    if msg.status == CustomerMessage.Status.READ and not msg.read_at:
        msg.read_at = now


RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


def refresh(msg: CustomerMessage, *, force: bool = False) -> CustomerMessage:
    """Ask the bridge how far a WhatsApp message got (not more than every 5 seconds). Email can't be asked."""
    from . import wpp

    if msg.channel != CustomerMessage.Channel.WHATSAPP or not msg.provider_id:
        return msg
    if msg.status not in ("queued", "sent", "delivered") or not msg.sent_at or msg.sent_at < timezone.now() - TRACK_FOR:
        return msg
    now = timezone.now()
    if not force and msg.status_checked_at and now - msg.status_checked_at < REFRESH_EVERY:
        return msg
    msg.status_checked_at = now
    try:
        ack = wpp.message_status(msg.provider_id).get("ack")
    except wpp.BridgeDown as exc:
        log.info("Couldn't check WhatsApp message %s: %s", msg.id, exc)
        msg.save(update_fields=["status_checked_at", "updated_at"])
        return msg
    new = wpp.ack_status(ack)
    if new == "failed":
        msg.status, msg.ack, msg.error = CustomerMessage.Status.FAILED, ack, f"WhatsApp couldn't deliver it (ack {ack})."
    elif new and RANK.get(new, 0) > RANK.get(msg.status, 0):  # ticks only ever move forward
        msg.status, msg.ack = new, ack
        _stamp(msg, now)
    msg.save()
    return msg


def status_note(msg: CustomerMessage) -> str:
    """What the status really means, in plain words."""
    s = msg.status
    if msg.channel == CustomerMessage.Channel.EMAIL:
        if s == "sent":
            return ("Accepted by the mail server. Delivery and bounces aren't reported back over SMTP, so check the "
                    "inbox or a bounce reply to be sure.")
        return msg.error
    note = {
        "queued": "WhatsApp has it; it hasn't reached WhatsApp's server yet (one clock).",
        "sent": "Reached WhatsApp's server (one tick); not on the customer's phone yet.",
        "delivered": "Delivered to the customer's phone (two ticks).",
        "read": "Read by the customer (blue ticks).",
    }.get(s, msg.error)
    if msg.allowlist_override:
        note = f"{note} Sent outside the allow-list (owner confirmed).".strip()
    return note
