"""Email contacts and email campaigns, the menu people open by scanning the code on their table, and unsubscribe.

People give an email at the counter, or to open the menu from their table. Offers only go to people who said yes,
and every offer email has a one-tap unsubscribe (link and List-Unsubscribe header), the business's name and postal
address. An approved campaign is queued and sent a few at a time within the daily limit; consent and the suppression
list are checked again just before each email."""

import hashlib
import json
import logging

from django.conf import settings
from django.core import signing
from django.db import models
from django.utils import timezone
from django.utils.html import escape
from rest_framework.exceptions import ValidationError

from audit.services import record

from .models import Campaign, CampaignRecipient, EmailContact, EmailSettings, EmailSuppression

log = logging.getLogger(__name__)

MENU_SALT = "vidhura.menu"
UNSUB_SALT = "vidhura.unsub"
CLICK_SALT = "vidhura.click"
EMAIL_AUDIENCES = {
    "subscribers": "Everyone who signed up for emails",
    "table_scan": "Signed up by scanning the menu code",
    "existing_customers": "Existing customers (bought at least once)",
    "lapsed_days": "No purchase in 90+ days",
    "service": "Customers of one service or product",
}


def _clean(email: str) -> str:
    email = (email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 254:
        raise ValidationError({"email": "That doesn't look like an email address."})
    return email


def upsert_contact(email: str, *, name="", phone="", customer=None, source=EmailContact.Source.MANUAL, location=None,
                   resource_name="", opted_in=None) -> EmailContact:
    email = _clean(email)
    c, made = EmailContact.objects.get_or_create(email=email, defaults={
        "name": name[:120], "phone": phone[:16], "customer": customer, "source": source, "location": location,
        "resource_name": resource_name[:60], "opted_in": bool(opted_in)})
    if not made:
        changed = []
        for field, value in (("name", name[:120]), ("phone", phone[:16]), ("customer", customer),
                             ("location", location), ("resource_name", resource_name[:60])):
            if value and not getattr(c, field):
                setattr(c, field, value)
                changed.append(field)
        # Someone who unsubscribed is opted back in only by their own sign-up (the menu code), never by staff.
        rejoin = c.unsubscribed_at is None or source == EmailContact.Source.TABLE_SCAN
        if opted_in is not None and opted_in != c.opted_in and (rejoin or not opted_in):
            c.opted_in = bool(opted_in)
            changed.append("opted_in")
            if opted_in:
                c.unsubscribed_at = None
                changed.append("unsubscribed_at")
                EmailSuppression.objects.filter(email=email, reason=EmailSuppression.Reason.UNSUBSCRIBED).delete()
        if changed:
            c.save(update_fields=[*changed, "updated_at"])
    return c


# ---- the menu behind the table's code ---------------------------------------------------------------------------------

def menu_token(location, resource=None) -> str:
    data = {"t": str(location.tenant_id), "l": str(location.id)}
    if resource is not None:
        data["r"] = str(resource.id)
    return signing.dumps(data, salt=MENU_SALT, compress=True)


def menu_url(location, resource=None) -> str:
    return f"{settings.WEB_URL}/m/{menu_token(location, resource)}"


def read_menu_token(token: str) -> dict:
    try:
        return signing.loads(token, salt=MENU_SALT)
    except signing.BadSignature:
        raise ValidationError({"detail": "This menu link isn't right. Ask the staff for a new one."}) from None


def public_menu(data: dict) -> dict:
    from catalog.models import Category, Item
    from resources.models import Resource
    from tenancy.models import Location, Tenant

    location = Location.objects.get(id=data["l"])
    table = Resource.objects.filter(id=data.get("r")).first() if data.get("r") else None
    tenant = Tenant.objects.get(id=location.tenant_id)
    # Open-price items (a typed-in price, the custom amount) have no price to show a guest.
    items = list(Item.objects.filter(is_active=True, is_combo=False, is_open_price=False).select_related("category")
                 .order_by("category__position", "position", "name"))
    cats = {c.id: c for c in Category.objects.filter(is_active=True)}
    groups: dict = {}
    for i in items:
        if i.category_id and i.category_id not in cats:
            continue
        key = i.category_id
        g = groups.setdefault(key, {"name": cats[key].name if key else "More", "items": []})
        g["items"].append({"name": i.name, "description": i.description, "price_paise": i.price_paise,
                           "kind": i.kind, "duration_min": i.duration_min, "sold_out": i.sold_out_on == timezone.localdate(),
                           "photo_url": i.photo.url if i.photo else ""})
    return {"business": tenant.name, "template": tenant.template, "location": location.name,
            "table": table.name if table else "", "categories": list(groups.values())}


def join_from_menu(data: dict, email: str, name: str, phone: str, opted_in: bool) -> EmailContact:
    from resources.models import Resource
    from tenancy.models import Location

    location = Location.objects.filter(id=data["l"]).first()
    table = Resource.objects.filter(id=data.get("r")).first() if data.get("r") else None
    c = upsert_contact(email, name=name, phone=phone, source=EmailContact.Source.TABLE_SCAN, location=location,
                       resource_name=table.name if table else "", opted_in=opted_in)
    record("marketing.menu_signup", entity=c, summary=f"{c.email} opened the menu" + (f" at {table.name}" if table else ""))
    return c


# ---- unsubscribe and the suppression list ------------------------------------------------------------------------------

def unsubscribe_url(contact: EmailContact, recipient=None) -> str:
    data = {"t": str(contact.tenant_id), "c": str(contact.id)}
    if recipient is not None:
        data["r"] = str(recipient.id)  # so the campaign's dashboard can count it
    return f"{settings.WEB_URL}/u/{signing.dumps(data, salt=UNSUB_SALT, compress=True)}"


def read_unsub_token(token: str) -> dict:
    try:
        return signing.loads(token, salt=UNSUB_SALT)
    except signing.BadSignature:
        raise ValidationError({"detail": "This link isn't right."}) from None


def unsubscribe(contact: EmailContact, recipient_id: str | None = None) -> EmailContact:
    """Stop offer emails to this address for good: the contact is opted out and the address goes on the suppression
    list, which every campaign checks again just before each email."""
    if contact.unsubscribed_at is None:
        contact.opted_in, contact.unsubscribed_at = False, timezone.now()
        contact.save(update_fields=["opted_in", "unsubscribed_at", "updated_at"])
        record("marketing.unsubscribed", entity=contact, summary=f"{contact.email} stopped offer emails")
    EmailSuppression.objects.get_or_create(email=contact.email,
                                           defaults={"reason": EmailSuppression.Reason.UNSUBSCRIBED})
    if recipient_id:
        CampaignRecipient.objects.filter(id=recipient_id, unsubscribed_at__isnull=True).update(
            unsubscribed_at=timezone.now())
    return contact


def suppress(email: str, reason: str = EmailSuppression.Reason.MANUAL, note: str = "") -> EmailSuppression:
    s, _ = EmailSuppression.objects.get_or_create(email=_clean(email), defaults={"reason": reason, "note": note[:200]})
    return s


def suppressed() -> set[str]:
    return set(EmailSuppression.objects.values_list("email", flat=True))


# ---- who an email campaign can go to ----------------------------------------------------------------------------------

def _days(params: dict) -> int:
    try:
        return min(max(int((params or {}).get("days") or 90), 7), 730)
    except (TypeError, ValueError):
        return 90


def audience_label(key: str, params: dict | None = None) -> str:
    from .studio import AUDIENCES

    params = params or {}
    if key == "lapsed_days":
        return f"No purchase in {_days(params)}+ days"
    if key == "service" and params.get("item"):
        from catalog.models import Item

        name = Item.objects.filter(id=params["item"]).values_list("name", flat=True).first()
        return f"Customers of {name}" if name else EMAIL_AUDIENCES["service"]
    return {**AUDIENCES, **EMAIL_AUDIENCES}.get(key, key)


def _segment_customers(key: str, params: dict):
    """The customers in a group, before any consent check (that comes next, so the owner sees who was left out)."""
    from datetime import timedelta

    from customers.models import Customer, CustomerService
    from sales.models import Order

    from .studio import AUDIENCES, audience

    if key == "existing_customers":
        return list(Customer.objects.filter(visits__gt=0))
    if key == "lapsed_days":
        return list(Customer.objects.filter(visits__gt=0,
                                            last_visit_at__lt=timezone.now() - timedelta(days=_days(params))))
    if key == "service":
        item = params.get("item")
        if not item:
            raise ValidationError({"item": "Pick the service or product."})
        linked = CustomerService.objects.filter(item_id=item).values("customer_id")
        bought = Order.objects.filter(status=Order.Status.PAID, lines__item_id=item, customer__isnull=False) \
            .values("customer_id")
        return list(Customer.objects.filter(models.Q(id__in=linked) | models.Q(id__in=bought)))
    if key in AUDIENCES:
        return audience(key)  # these groups already hold only customers who said yes to offers
    raise ValidationError({"audience": "Pick an audience from the list."})


def resolve(key: str, params: dict | None = None, *, create: bool = False) -> dict:
    """Who in a group can get an offer email, and why the rest can't: no email, never said yes, unsubscribed, or on
    the suppression list. With create, contacts are made for customers who said yes to offers but have no contact yet
    (their consent comes from the customer record) and returned in `people`."""
    params = params or {}
    stop = suppressed()
    counts = {"matched": 0, "no_email": 0, "no_consent": 0, "unsubscribed": 0, "suppressed": 0, "eligible": 0}
    people: list[EmailContact] = []
    seen: set[str] = set()

    def consider(contact, email, consent) -> bool:
        if contact is not None and contact.unsubscribed_at:
            counts["unsubscribed"] += 1
        elif email in stop:
            counts["suppressed"] += 1
        elif not consent:
            counts["no_consent"] += 1
        elif email in seen:
            return False
        else:
            seen.add(email)
            counts["eligible"] += 1
            return True
        return False

    if key in ("subscribers", "table_scan"):
        qs = EmailContact.objects.all()
        if key == "table_scan":
            qs = qs.filter(source=EmailContact.Source.TABLE_SCAN)
        for c in qs:
            counts["matched"] += 1
            if consider(c, c.email, c.opted_in):
                people.append(c)
    else:
        customers = _segment_customers(key, params)
        ids = [c.id for c in customers]
        linked: dict = {}
        for c in EmailContact.objects.filter(customer_id__in=ids).order_by("created_at"):
            linked.setdefault(c.customer_id, c)
        by_email = {c.email: c for c in EmailContact.objects.filter(
            email__in=[(c.email or "").strip().lower() for c in customers if c.email])}
        for cust in customers:
            counts["matched"] += 1
            email = (cust.email or "").strip().lower()
            contact = by_email.get(email) if email else linked.get(cust.id)
            email = email or (contact.email if contact else "")
            if not email:
                counts["no_email"] += 1
                continue
            # A "no" on the customer record always wins. Otherwise the contact's own yes, or the customer's yes to
            # offers (unless they said no when they gave this email at the menu).
            consent = cust.marketing_opt_in is not False and (bool(contact and contact.opted_in) or (
                cust.marketing_opt_in is True and (contact is None or contact.source != EmailContact.Source.TABLE_SCAN)))
            if consider(contact, email, consent) and create:
                if contact is None:
                    contact = EmailContact.objects.create(email=email, name=cust.name[:120], phone=cust.phone[:16],
                                                          customer=cust, source=EmailContact.Source.BILL, opted_in=True)
                elif not contact.customer_id or not contact.opted_in:
                    contact.customer, contact.opted_in = contact.customer or cust, True  # consent from the customer
                    contact.save(update_fields=["customer", "opted_in", "updated_at"])
                people.append(contact)
    return {"key": key, "params": params, "label": audience_label(key, params), **counts,
            **({"people": people} if create else {})}


def email_audience(key: str, params: dict | None = None) -> list[EmailContact]:
    return resolve(key, params, create=True)["people"]


def email_audiences() -> list[dict]:
    from .studio import AUDIENCES

    keys = [*EMAIL_AUDIENCES, *(k for k in AUDIENCES if k != "all")]
    out = []
    for k in keys:
        if k == "service":
            continue  # needs a service picked first
        r = resolve(k, {"days": 90} if k == "lapsed_days" else {})
        out.append({"key": k, "label": r["label"], "count": r["eligible"], "matched": r["matched"],
                    "no_email": r["no_email"], "no_consent": r["no_consent"], "unsubscribed": r["unsubscribed"],
                    "suppressed": r["suppressed"]})
    return out


def create_email_campaign(*, name: str, subject: str, message: str, audience_key: str, offer, by,
                          params: dict | None = None, objective: str = "") -> Campaign:
    if not subject.strip():
        raise ValidationError({"subject": "Give the email a subject."})
    r = resolve(audience_key, params, create=True)
    people = r["people"]
    if not people:
        raise ValidationError({"audience": (
            f"Nobody in this group can get offer emails yet: {r['no_email']} have no email, {r['no_consent']} haven't "
            f"said yes to offers, {r['unsubscribed'] + r['suppressed']} unsubscribed.")})
    campaign = Campaign.objects.create(name=name, message=message, subject=subject[:150], channel="email", offer=offer,
                                       audience=audience_key, audience_params=r["params"], objective=objective[:300],
                                       created_by=by)
    used: set = set()
    for c in people:
        if c.customer_id and c.customer_id in used:
            continue  # one email per customer, even with two addresses
        used.add(c.customer_id)
        CampaignRecipient.objects.create(campaign=campaign, customer=c.customer, email=c.email, contact=c)
    campaign.audience_size = campaign.recipients.count()
    campaign.save(update_fields=["audience_size", "updated_at"])
    return campaign


# ---- the email itself -------------------------------------------------------------------------------------------------

def _paragraphs(text: str) -> str:
    return "".join(f'<p style="margin:0 0 12px;font-size:15px;line-height:1.55">{escape(p)}</p>'
                   for p in text.split("\n") if p.strip())


def email_settings() -> EmailSettings:
    return EmailSettings.objects.first() or EmailSettings.objects.create()


def postal_address() -> str:
    """The address every offer email carries (anti-spam rules): the one set for email, else the first outlet's."""
    from tenancy.models import Location

    s = email_settings()
    if s.postal_address:
        return s.postal_address
    loc = Location.objects.filter(is_active=True).order_by("created_at").first()
    if loc is None:
        return ""
    return ", ".join(p for p in (loc.address_line1, loc.address_line2, loc.city, loc.pincode) if p)


def click_url(recipient: CampaignRecipient) -> str:
    token = signing.dumps({"t": str(recipient.tenant_id), "r": str(recipient.id)}, salt=CLICK_SALT, compress=True)
    return f"{settings.WEB_URL}/c/{token}"


def read_click_token(token: str) -> dict:
    try:
        return signing.loads(token, salt=CLICK_SALT)
    except signing.BadSignature:
        raise ValidationError({"detail": "This link isn't right."}) from None


def click_target() -> str:
    """Where the email's button goes: the business's menu or services page."""
    from tenancy.models import Location

    loc = Location.objects.filter(is_active=True).order_by("created_at").first()
    return menu_url(loc) if loc else settings.WEB_URL


def render(campaign: Campaign, recipient: CampaignRecipient | None, business: str) -> dict:
    """The email exactly as one person gets it (or as a sample, for the preview): subject, text, HTML, and the
    unsubscribe link that also goes in the List-Unsubscribe header."""
    contact = recipient.contact if recipient else None
    first = ((contact.name if contact else "") or (recipient.customer.name if recipient and recipient.customer_id
                                                   else "") or "").split(" ")[0] or ("there" if recipient else "Asha")
    subject = campaign.subject.replace("{name}", first)
    body = campaign.message.replace("{name}", first)
    unsub = unsubscribe_url(contact, recipient) if contact else f"{settings.WEB_URL}/u/sample"
    button = click_url(recipient) if recipient else click_target()
    code = (f'<p style="margin:16px 0;padding:14px;border:1px dashed #c2381b;border-radius:12px;text-align:center;'
            f'font-size:18px;font-weight:700;letter-spacing:2px;color:#c2381b">{escape(campaign.offer.code)}</p>'
            if campaign.offer_id else "")
    cta = (f'<p style="margin:18px 0 6px"><a href="{escape(button)}" style="display:inline-block;background:#c2381b;'
           f'color:#ffffff;text-decoration:none;font-weight:700;padding:12px 20px;border-radius:10px">'
           f'See what we offer</a></p>')
    address = postal_address()
    why = f"You're getting this because you said yes to offers from {business}."
    footer = (f'{escape(business)}{(" · " + escape(address)) if address else ""}<br>{escape(why)} '
              f'<a href="{escape(unsub)}" style="color:#7d756c">Unsubscribe</a><br>')
    from messaging import email

    html = email.layout(business, subject, _paragraphs(body) + code + cta, footer)
    text = (f"{body}\n\n"
            + (f"Code: {campaign.offer.code}\n" if campaign.offer_id else "")
            + f"See what we offer: {button}\n\n{business}" + (f", {address}" if address else "")
            + f"\n{why}\nUnsubscribe: {unsub}")
    return {"subject": subject, "text": text, "html": html, "unsubscribe_url": unsub}


def fingerprint(campaign: Campaign) -> str:
    raw = json.dumps([campaign.subject, campaign.message, campaign.offer.code if campaign.offer_id else "",
                      campaign.audience, campaign.audience_params, campaign.audience_size], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


# ---- approving, queueing and sending within the daily limit -------------------------------------------------------------

STALE_SENDING = 30  # minutes: a claim this old was interrupted; it is marked failed, never sent twice


def sent_last_24h() -> int:
    """Emails the server's mail account accepted in the last 24 hours (all businesses share one SMTP account, so
    all are counted when the read-only reporting connection allows it; otherwise this business's)."""
    from datetime import timedelta

    from messaging.models import EmailMessage

    since = timezone.now() - timedelta(hours=24)
    try:
        return EmailMessage.all_objects.using("platform").filter(status="sent", created_at__gte=since).count()
    except Exception:  # noqa: BLE001 - the reporting connection isn't available here
        return EmailMessage.objects.filter(status="sent", created_at__gte=since).count()


def budget() -> int:
    return max(0, email_settings().daily_cap - sent_last_24h())


def approve_and_send(campaign: Campaign, membership, given_fingerprint: str = "") -> Campaign:
    """The owner's explicit yes: the exact email they previewed is approved and queued. Emails then go out a few at a
    time within the daily limit (now in the background, and every scheduler run after) until everyone has theirs."""
    from django.db import transaction

    if campaign.channel != "email":
        raise ValidationError({"detail": "This isn't an email campaign."})
    if campaign.status != Campaign.Status.DRAFT:
        raise ValidationError({"detail": "This campaign was already approved or cancelled; it won't be sent again."})
    current = fingerprint(campaign)
    if given_fingerprint and given_fingerprint != current:
        from messaging.outbox import Changed

        raise Changed({"detail": "The email changed since the preview. Look at it again before approving."})
    now = timezone.now()
    campaign.status, campaign.sent_at = Campaign.Status.SENDING, now
    campaign.approved_at, campaign.approved_by, campaign.approved_fingerprint = now, membership, current
    campaign.save(update_fields=["status", "sent_at", "approved_at", "approved_by", "approved_fingerprint",
                                 "updated_at"])
    record("marketing.campaign_approved", entity=campaign,
           summary=f"{campaign.name}: approved, emailing {campaign.audience_size} people within the daily limit")
    cid, tid = campaign.id, campaign.tenant_id
    transaction.on_commit(lambda: _start_drip(cid, tid))
    return campaign


def _start_drip(campaign_id, tenant_id) -> None:
    import threading

    threading.Thread(target=_drip, args=(campaign_id, tenant_id), daemon=True).start()


def _drip(campaign_id, tenant_id) -> None:
    from django.db import connection

    from core.context import tenant_context

    try:
        with tenant_context(tenant_id):
            process_queue(campaign_id=campaign_id)
    except Exception:  # noqa: BLE001 - the scheduler picks up whatever is left
        log.exception("Email campaign %s: background sending stopped", campaign_id)
    finally:
        connection.close()


def _claim(r_id) -> bool:
    return CampaignRecipient.objects.filter(id=r_id, status=CampaignRecipient.Status.QUEUED).update(
        status=CampaignRecipient.Status.SENDING, updated_at=timezone.now()) == 1


def _send_one(campaign: Campaign, r: CampaignRecipient, business: str, reply_to: str) -> str:
    """Send to one claimed recipient, checking consent again first. Returns the recipient's new status."""
    from email.utils import make_msgid

    from messaging import email

    contact = r.contact
    said_no = r.customer_id is not None and r.customer.marketing_opt_in is False
    if contact is None or contact.unsubscribed_at or not contact.opted_in or said_no:
        r.status, r.error = CampaignRecipient.Status.CANCELLED, "Unsubscribed or no longer said yes to offers."
    elif EmailSuppression.objects.filter(email=r.email).exists():
        r.status, r.error = CampaignRecipient.Status.CANCELLED, "On the suppression list."
    else:
        mail = render(campaign, r, business)
        domain = (email.from_address().rsplit("@", 1)[-1] or "vidhura.local").strip()
        message_id = make_msgid(domain=domain)
        try:
            how = email.send(r.email, mail["subject"], mail["text"], mail["html"], feature="email.marketing",
                             module="marketing", from_name=business, reply_to=reply_to,
                             unsubscribe_url=mail["unsubscribe_url"], headers={"Message-ID": message_id})
        except Exception as exc:  # noqa: BLE001 - one bad address must not stop the campaign
            r.status, r.error = CampaignRecipient.Status.FAILED, (str(exc) or "The mail server refused it.")[:300]
        else:
            r.sent_at = timezone.now()
            if how == "email":
                r.status, r.provider_id, r.error = CampaignRecipient.Status.SENT, message_id, ""
                contact.last_emailed_at = r.sent_at
                contact.save(update_fields=["last_emailed_at", "updated_at"])
            else:
                r.status, r.error = CampaignRecipient.Status.HELD, ("Email isn't set up (SMTP_USER and SMTP_PASSWORD "
                                                                    "missing): kept as a preview, not sent.")
    r.save(update_fields=["status", "error", "sent_at", "provider_id", "updated_at"])
    return r.status


def finish_if_done(campaign: Campaign) -> bool:
    open_ = campaign.recipients.filter(status__in=[CampaignRecipient.Status.QUEUED, CampaignRecipient.Status.SENDING])
    if open_.exists():
        return False
    accepted = campaign.recipients.filter(status=CampaignRecipient.Status.SENT).count()
    held = campaign.recipients.filter(status=CampaignRecipient.Status.HELD).count()
    Campaign.objects.filter(id=campaign.id).update(status=Campaign.Status.SENT, sent_count=accepted,
                                                   updated_at=timezone.now())
    campaign.status, campaign.sent_count = Campaign.Status.SENT, accepted
    record("marketing.campaign_sent", entity=campaign,
           summary=f"{campaign.name}: {accepted} accepted by the mail server" + (f", {held} kept as previews" if held
                                                                               else ""))
    return True


def process_queue(campaign_id=None, limit: int | None = None, sleep: bool = True) -> dict:
    """Send queued campaign emails for this business, oldest approved campaign first, within what is left of the daily
    limit. Each recipient is claimed before sending, so two runs at once can never email the same person twice."""
    import time
    from datetime import timedelta

    from core.context import current_tenant_id
    from messaging import email
    from tenancy.models import Tenant

    out = {"sent": 0, "held": 0, "failed": 0, "skipped": 0, "waiting": 0}
    stale = timezone.now() - timedelta(minutes=STALE_SENDING)
    CampaignRecipient.objects.filter(status=CampaignRecipient.Status.SENDING, updated_at__lt=stale).update(
        status=CampaignRecipient.Status.FAILED, error="Interrupted while sending; not tried again so nobody gets it twice.")
    campaigns = Campaign.objects.filter(status=Campaign.Status.SENDING, channel="email").order_by("approved_at")
    if campaign_id:
        campaigns = campaigns.filter(id=campaign_id)
    campaigns = list(campaigns)
    if not campaigns:
        return out
    s = email_settings()
    live = email.ready()
    left = budget() if live else None  # previews cost nothing and don't use up the limit
    business = Tenant.objects.get(id=current_tenant_id()).name
    done = 0
    for campaign in campaigns:
        for r_id in list(campaign.recipients.filter(status=CampaignRecipient.Status.QUEUED).order_by("created_at")
                         .values_list("id", flat=True)):
            if (left is not None and left <= 0) or (limit is not None and done >= limit):
                break
            if not _claim(r_id):
                continue  # another run has it
            r = CampaignRecipient.objects.select_related("contact", "customer").get(id=r_id)
            status = _send_one(campaign, r, business, s.reply_to)
            done += 1
            key = {"sent": "sent", "held": "held", "failed": "failed"}.get(status, "skipped")
            out[key] += 1
            if status == CampaignRecipient.Status.SENT and left is not None:
                left -= 1
                if sleep and s.gap_seconds:
                    time.sleep(s.gap_seconds)
        finish_if_done(campaign)
        out["waiting"] += campaign.recipients.filter(status=CampaignRecipient.Status.QUEUED).count()
    return out


def send_email_campaign(campaign: Campaign, membership=None, given_fingerprint: str = "") -> Campaign:
    """Kept for callers of the old name: approval and queueing (the emails go out within the daily limit)."""
    return approve_and_send(campaign, membership, given_fingerprint)


# ---- what a campaign did, honestly ------------------------------------------------------------------------------------

NOT_TRACKED_OPENS = ("Not tracked. Open pixels are blocked or loaded by Gmail and Apple Mail's privacy proxies, so "
                     "open counts would be wrong.")
NEEDS_PROVIDER = ("Needs a provider that reports back (Amazon SES with SNS notifications) or a bounce-mailbox reader. "
                  "SMTP only says the mail server accepted the email.")


def email_stats(campaign: Campaign) -> dict:
    """Counts per recipient status, clicks and unsubscribes, and each metric labelled with whether it can be known."""
    from django.db.models import Count

    by = {row["status"]: row["n"] for row in campaign.recipients.values("status").annotate(n=Count("id"))}
    clicks = campaign.recipients.filter(clicked_at__isnull=False).count()
    unsubs = campaign.recipients.filter(unsubscribed_at__isnull=False).count()
    accepted, held, failed = by.get("sent", 0), by.get("held", 0), by.get("failed", 0)
    attempted = accepted + held + failed
    metrics = [
        {"key": "attempted", "label": "Attempted", "value": attempted, "tracked": True,
         "note": "Emails Vidhura tried to send (accepted, held or failed)."},
        {"key": "accepted", "label": "Accepted by the mail server", "value": accepted, "tracked": True,
         "note": "Gmail's SMTP server took the email. This is not proof it reached the inbox."},
        {"key": "held", "label": "Kept as previews", "value": held, "tracked": True,
         "note": "Email wasn't set up when it was their turn, so nothing went out."},
        {"key": "failed", "label": "Failed", "value": failed, "tracked": True,
         "note": "The mail server refused the email (each recipient shows why)."},
        {"key": "delivered", "label": "Delivered", "value": None, "tracked": False, "note": NEEDS_PROVIDER},
        {"key": "bounced", "label": "Bounced", "value": None, "tracked": False, "note": NEEDS_PROVIDER},
        {"key": "opens", "label": "Opens", "value": None, "tracked": False, "note": NOT_TRACKED_OPENS},
        {"key": "clicks", "label": "Clicked the button", "value": clicks, "tracked": True,
         "note": "People who tapped the email's button (counted once each)."},
        {"key": "unsubscribes", "label": "Unsubscribed", "value": unsubs, "tracked": True,
         "note": "Unsubscribed from this email's link."},
    ]
    return {"queued": by.get("queued", 0) + by.get("sending", 0), "accepted": accepted, "held": held,
            "failed": failed, "skipped": by.get("cancelled", 0), "attempted": attempted, "clicks": clicks,
            "unsubscribes": unsubs, "metrics": metrics}
