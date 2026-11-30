"""Finding opportunities. Deterministic rules over the tested report functions produce proposals; the language
model only explains them. Every proposal states its assumptions in its evidence.
"""

import math
import secrets
from datetime import timedelta

from django.utils import timezone

from catalog.models import Item, PriceChange
from customers import services as customer_services
from sales import reports
from tenancy.models import Tenant

from .models import Proposal

# Target gross margin (price before GST minus cost, over price before GST) by industry. Owners can tune later.
# A kirana sells most things at the printed MRP on thin margins, so it only hears about real squeezes.
TARGET_MARGIN_PCT = {"cafe": 65, "salon": 70, "retail": 12, "bakery": 50, "boutique": 45, "gym": 60, "services": 60}
MAX_PRICE_RISE_PCT = 15  # never propose more than a 15% rise at once
MIN_UNITS_30D = 5  # ignore items that barely sell
WIN_BACK_ASSUMED_RETURN_RATE = 0.2  # stated in the evidence, never hidden
WIN_BACK_MIN_AUDIENCE = 3


def _nice_price(paise: int) -> int:
    """Round up to a price a shop would print: ₹5 steps under ₹200, ₹10 under ₹1,000, ₹50 above."""
    rupees = paise / 100
    step = 5 if rupees < 200 else 10 if rupees < 1000 else 50
    return int(math.ceil(rupees / step) * step * 100)


def _net(price_paise: int, item: Item) -> float:
    return price_paise * 10000 / (10000 + item.tax_bp) if item.inclusive else float(price_paise)


def _has_proposal(target_key: str) -> bool:
    recent = timezone.now() - timedelta(days=30)
    return Proposal.objects.filter(target_key=target_key).filter(
        status__in=[Proposal.Status.OPEN, Proposal.Status.APPLIED]).filter(created_at__gte=recent).exists()


def price_proposals(template: str, location_ids=None) -> list[Proposal]:
    target = TARGET_MARGIN_PCT.get(template, 50)
    perf = reports.item_performance(30, location_ids)
    by_item = {r["item_id"]: r for r in perf["items"] if r["item_id"]}
    created = []
    since = timezone.now() - timedelta(days=45)
    for item in Item.objects.filter(id__in=list(by_item), is_active=True, is_open_price=False).prefetch_related("variants"):
        if any(v.is_active for v in item.variants.all()) or item.cost_paise is None:
            continue  # sizes are priced one by one by the owner for now
        row = by_item[str(item.id)]
        if row["qty"] < MIN_UNITS_30D:
            continue
        net = _net(item.price_paise, item)
        margin_now = (net - item.cost_paise) * 100 / net if net else 0
        cost_rise = (PriceChange.objects.filter(item=item, field=PriceChange.Field.COST, created_at__gte=since)
                     .order_by("-created_at").first())
        rose = cost_rise is not None and (cost_rise.old_paise or 0) < (cost_rise.new_paise or 0)
        if margin_now >= target - 3 or not (rose or margin_now < target - 10):
            continue
        key = f"item:{item.id}"
        if _has_proposal(key):
            continue
        needed_net = item.cost_paise / (1 - target / 100)
        needed_price = needed_net * (10000 + item.tax_bp) / 10000 if item.inclusive else needed_net
        new_price = min(_nice_price(int(needed_price)), _nice_price(int(item.price_paise * (1 + MAX_PRICE_RISE_PCT / 100))))
        if new_price <= item.price_paise:
            continue
        units = row["qty"]
        gain = int((_net(new_price, item) - net) * units)
        new_margin = (_net(new_price, item) - item.cost_paise) * 100 / _net(new_price, item)
        evidence = {
            "units_last_30_days": units, "current_price_paise": item.price_paise, "proposed_price_paise": new_price,
            "unit_cost_paise": item.cost_paise, "current_margin_pct": round(margin_now, 1),
            "margin_after_pct": round(new_margin, 1), "target_margin_pct": target,
            "assumption": "Same number sold per month at the new price.",
        }
        if rose:
            evidence["cost_change"] = {"old_paise": cost_rise.old_paise, "new_paise": cost_rise.new_paise,
                                       "on": timezone.localtime(cost_rise.created_at).date().isoformat()}
        why = (f"cost went up from ₹{cost_rise.old_paise / 100:,.0f} to ₹{cost_rise.new_paise / 100:,.0f}" if rose
               else f"margin is {margin_now:.0f}%, below the {target}% target")
        created.append(Proposal.objects.create(
            kind=Proposal.Kind.PRICE_CHANGE, target_key=key,
            title=f"Raise {item.name} to ₹{new_price / 100:,.0f}",
            summary=(f"{item.name}'s {why}. At ₹{new_price / 100:,.0f} (now ₹{item.price_paise / 100:,.0f}) the margin "
                     f"goes back to {new_margin:.0f}%, about ₹{gain / 100:,.0f} more a month at {units:g} sold a month."),
            evidence=evidence, impact_paise=gain,
            payload={"item_id": str(item.id), "old_price_paise": item.price_paise, "new_price_paise": new_price},
            expires_at=timezone.now() + timedelta(days=14),
        ))
    return created


def win_back_proposal(tenant: Tenant) -> Proposal | None:
    key = "win_back"
    if _has_proposal(key):
        return None
    audience = list(customer_services.due_back().filter(marketing_opt_in=True))
    if len(audience) < WIN_BACK_MIN_AUDIENCE:
        return None
    total_visits = sum(c.visits for c in audience)
    avg_bill = int(sum(c.spend_paise for c in audience) / total_visits) if total_visits else 0
    expected = int(len(audience) * WIN_BACK_ASSUMED_RETURN_RATE * avg_bill * 0.9)  # after the 10% offer
    code = f"COMEBACK{secrets.token_hex(2).upper()}"
    vocab_customers = {"cafe": "guests", "salon": "clients", "gym": "members"}.get(tenant.template, "customers")
    message = (f"Hi {{name}}, we miss you at {tenant.name}! Here's 10% off your next visit with code {code}, "
               f"valid for 14 days. See you soon.")
    return Proposal.objects.create(
        kind=Proposal.Kind.WIN_BACK, target_key=key,
        title=f"Win back {len(audience)} {vocab_customers} who are due a visit",
        summary=(f"{len(audience)} regulars who opted in haven't been back for over 30 days. Send them a 10% offer on "
                 f"WhatsApp. If 1 in 5 return, that's about ₹{expected / 100:,.0f}."),
        evidence={"audience": len(audience), "average_bill_paise": avg_bill, "offer_pct": 10, "valid_days": 14,
                  "assumed_return_rate": WIN_BACK_ASSUMED_RETURN_RATE,
                  "assumption": "1 in 5 come back within 14 days and spend their usual amount, less the offer."},
        impact_paise=expected,
        payload={"customer_ids": [str(c.id) for c in audience], "offer_code": code, "offer_pct": 10, "valid_days": 14,
                 "message": message},
        expires_at=timezone.now() + timedelta(days=7),
    )


def find_opportunities(tenant: Tenant, location_ids=None) -> list[Proposal]:
    Proposal.objects.filter(status=Proposal.Status.OPEN, expires_at__lt=timezone.now()).update(
        status=Proposal.Status.EXPIRED)
    created = price_proposals(tenant.template, location_ids)
    if (wb := win_back_proposal(tenant)) is not None:
        created.append(wb)
    return created
