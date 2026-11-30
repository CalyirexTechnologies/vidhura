"""Offers at the counter and campaigns to opted-in customers. Sending is metered; dev mode only logs."""

from decimal import ROUND_HALF_UP, Decimal

from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record
from messaging.service import send_marketing

from .models import Campaign, CampaignRecipient, Offer


def find_offer(code: str, gross_paise: int) -> Offer:
    offer = Offer.objects.filter(code__iexact=(code or "").strip()).first()
    today = timezone.localdate()
    if offer is None or not offer.is_active:
        raise ValidationError({"offer_code": "That offer code is not valid."})
    if (offer.valid_from and today < offer.valid_from) or (offer.valid_until and today > offer.valid_until):
        raise ValidationError({"offer_code": "That offer has expired."})
    if offer.max_uses is not None and offer.uses >= offer.max_uses:
        raise ValidationError({"offer_code": "That offer has been fully used."})
    if gross_paise < offer.min_bill_paise:
        raise ValidationError({"offer_code": f"This offer needs a bill of ₹{offer.min_bill_paise / 100:,.0f} or more."})
    return offer


def offer_discount(offer: Offer, gross_paise: int) -> int:
    if offer.kind == Offer.Kind.PERCENT:
        amount = int((Decimal(gross_paise) * offer.value / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    else:
        amount = offer.value
    if offer.max_discount_paise is not None:
        amount = min(amount, offer.max_discount_paise)
    return min(amount, gross_paise)


def count_use(offer: Offer) -> None:
    Offer.objects.filter(id=offer.id).update(uses=F("uses") + 1)


def create_campaign(*, name: str, message: str, customers, offer: Offer | None, by, proposal_id=None) -> Campaign:
    campaign = Campaign.objects.create(name=name, message=message, offer=offer, created_by=by, proposal_id=proposal_id)
    count = 0
    for customer in customers:
        if customer.marketing_opt_in is not True:
            continue  # only people who said yes
        CampaignRecipient.objects.create(campaign=campaign, customer=customer, phone=customer.phone)
        count += 1
    campaign.audience_size = count
    campaign.save(update_fields=["audience_size", "updated_at"])
    return campaign


def personalise(message: str, customer) -> str:
    first = (customer.name or "").split(" ")[0] or "there"
    return message.replace("{name}", first)


def _drip(campaign_id, tenant_id) -> None:
    """Send a campaign's WhatsApp messages one at a time with a gap, up to the daily cap."""
    import time
    from datetime import timedelta

    from django.conf import settings
    from django.db import connection

    from core.context import tenant_context
    from messaging import wpp
    from messaging.compose import wa_frame
    from metering import credits

    cfg = settings.WHATSAPP
    try:
        # One audit line for the credits this run used (each message is still its own ledger entry).
        with tenant_context(tenant_id), credits.audit_batch():
            campaign = Campaign.objects.get(id=campaign_id)
            since = timezone.now() - timedelta(hours=24)
            budget = max(0, cfg["OFFER_DAILY_CAP"] - CampaignRecipient.objects.filter(
                status=CampaignRecipient.Status.SENT, sent_at__gte=since, campaign__channel="whatsapp").count())
            for r in campaign.recipients.select_related("customer").filter(status=CampaignRecipient.Status.QUEUED):
                if budget <= 0:
                    break  # the rest wait in the queue for tomorrow's send
                try:
                    wpp.send_text(r.phone, wa_frame(personalise(campaign.message, r.customer)),
                                  feature="whatsapp.marketing", module="marketing")
                    r.status, r.sent_at = CampaignRecipient.Status.SENT, timezone.now()
                    budget -= 1
                except Exception:  # noqa: BLE001 - one number failing must not stop the rest
                    r.status = CampaignRecipient.Status.FAILED
                r.save(update_fields=["status", "sent_at", "updated_at"])
                Campaign.objects.filter(id=campaign.id).update(
                    sent_count=campaign.recipients.filter(status=CampaignRecipient.Status.SENT).count())
                time.sleep(cfg["OFFER_GAP_SECONDS"])
    finally:
        connection.close()


def send_campaign(campaign: Campaign) -> Campaign:
    from messaging.service import wpp_live

    if campaign.channel != "email" and wpp_live():
        import threading

        from django.db import transaction

        campaign.status, campaign.sent_at = Campaign.Status.SENT, timezone.now()
        campaign.save(update_fields=["status", "sent_at", "updated_at"])
        record("marketing.campaign_sent", entity=campaign,
               summary=f"{campaign.name}: sending to {campaign.audience_size} customers on WhatsApp, one at a time")
        cid, tid = campaign.id, campaign.tenant_id
        transaction.on_commit(lambda: threading.Thread(target=_drip, args=(cid, tid), daemon=True).start())
        return campaign
    sent = 0
    for r in campaign.recipients.select_related("customer").filter(status=CampaignRecipient.Status.QUEUED):
        try:
            send_marketing(r.phone, personalise(campaign.message, r.customer))
            r.status, r.sent_at = CampaignRecipient.Status.SENT, timezone.now()
            sent += 1
        except Exception:  # noqa: BLE001 - one failed number must not stop the campaign
            r.status = CampaignRecipient.Status.FAILED
        r.save(update_fields=["status", "sent_at", "updated_at"])
    campaign.status, campaign.sent_count, campaign.sent_at = Campaign.Status.SENT, sent, timezone.now()
    campaign.save(update_fields=["status", "sent_count", "sent_at", "updated_at"])
    record("marketing.campaign_sent", entity=campaign, summary=f"{campaign.name}: sent to {sent} customers")
    return campaign


def cancel_campaign(campaign: Campaign) -> Campaign:
    campaign.recipients.filter(status=CampaignRecipient.Status.QUEUED).update(status=CampaignRecipient.Status.CANCELLED)
    if campaign.offer_id:
        Offer.objects.filter(id=campaign.offer_id).update(is_active=False)
    campaign.status = Campaign.Status.CANCELLED
    campaign.save(update_fields=["status", "updated_at"])
    record("marketing.campaign_cancelled", entity=campaign, summary=f"{campaign.name}: cancelled, offer withdrawn")
    return campaign


def results(campaign: Campaign) -> dict:
    """What the campaign brought in: bills that used its offer code."""
    from django.db.models import Count, Sum

    from sales.models import Order

    if not campaign.offer_id:
        return {"visits": 0, "revenue_paise": 0}
    agg = Order.objects.filter(offer_id=campaign.offer_id, status=Order.Status.PAID).aggregate(
        visits=Count("id"), revenue=Sum("total_paise"))
    return {"visits": agg["visits"] or 0, "revenue_paise": agg["revenue"] or 0}
