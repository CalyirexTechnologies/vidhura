"""Apply, undo and dismiss. The owner's tap makes the change; the proposal records exactly how to reverse it."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record
from catalog.models import Item, PriceChange
from catalog.services import change_price
from customers.models import Customer
from marketing.models import Campaign, Offer
from marketing.services import cancel_campaign, create_campaign, send_campaign

from .models import Proposal


def _decide(proposal: Proposal, status: str, membership) -> None:
    proposal.status, proposal.decided_by, proposal.decided_at = status, membership, timezone.now()


@transaction.atomic
def apply(proposal: Proposal, membership) -> Proposal:
    proposal = Proposal.objects.select_for_update().get(id=proposal.id)
    if proposal.status != Proposal.Status.OPEN:
        raise ValidationError({"detail": "This proposal is no longer open."})
    p = proposal.payload
    if proposal.kind == Proposal.Kind.PRICE_CHANGE:
        item = Item.objects.select_for_update().get(id=p["item_id"])
        if item.price_paise != p["old_price_paise"]:
            raise ValidationError({"detail": f"{item.name}'s price changed since this was proposed. Refresh proposals."})
        change_price(item, p["new_price_paise"], membership, source=PriceChange.Source.AI_PROPOSAL)
        proposal.undo = {"item_id": p["item_id"], "price_paise": p["old_price_paise"],
                         "expect_price_paise": p["new_price_paise"]}
    elif proposal.kind == Proposal.Kind.WIN_BACK:
        offer = Offer.objects.create(code=p["offer_code"], name=proposal.title, kind=Offer.Kind.PERCENT,
                                     value=p["offer_pct"], valid_from=timezone.localdate(),
                                     valid_until=timezone.localdate() + timedelta(days=p["valid_days"]),
                                     source=Offer.Source.AI_PROPOSAL, proposal_id=proposal.id)
        customers = Customer.objects.filter(id__in=p["customer_ids"])
        campaign = create_campaign(name=proposal.title, message=p["message"], customers=customers, offer=offer,
                                   by=membership, proposal_id=proposal.id)
        send_campaign(campaign)
        proposal.undo = {"campaign_id": str(campaign.id), "offer_id": str(offer.id)}
    else:
        raise ValidationError({"detail": "Unknown proposal."})
    _decide(proposal, Proposal.Status.APPLIED, membership)
    proposal.save()
    record("ai.proposal_applied", entity=proposal, summary=f"Applied AI proposal: {proposal.title}",
           after={"kind": proposal.kind, "payload": proposal.payload})
    return proposal


@transaction.atomic
def undo(proposal: Proposal, membership) -> Proposal:
    proposal = Proposal.objects.select_for_update().get(id=proposal.id)
    if proposal.status != Proposal.Status.APPLIED:
        raise ValidationError({"detail": "Only an applied proposal can be undone."})
    u = proposal.undo
    if proposal.kind == Proposal.Kind.PRICE_CHANGE:
        item = Item.objects.select_for_update().get(id=u["item_id"])
        if item.price_paise != u["expect_price_paise"]:
            raise ValidationError({"detail": f"{item.name}'s price has changed again since; change it by hand."})
        change_price(item, u["price_paise"], membership, source=PriceChange.Source.UNDO)
    elif proposal.kind == Proposal.Kind.WIN_BACK:
        campaign = Campaign.objects.filter(id=u.get("campaign_id")).first()
        if campaign:
            cancel_campaign(campaign)  # withdraws the offer code; messages already sent can't be recalled
    _decide(proposal, Proposal.Status.UNDONE, membership)
    proposal.save()
    record("ai.proposal_undone", entity=proposal, summary=f"Undid AI proposal: {proposal.title}")
    return proposal


def dismiss(proposal: Proposal, membership) -> Proposal:
    if proposal.status != Proposal.Status.OPEN:
        raise ValidationError({"detail": "This proposal is no longer open."})
    _decide(proposal, Proposal.Status.DISMISSED, membership)
    proposal.save()
    record("ai.proposal_dismissed", entity=proposal, summary=f"Dismissed AI proposal: {proposal.title}")
    return proposal
