"""record_cost(): the single entry point every paid provider call must go through (spec §18)."""

import logging
from decimal import ROUND_HALF_UP, Decimal

from core.context import current_membership_id, current_tenant_id, current_user_id, request_meta

from . import credits, pricebook
from .models import CostEvent

log = logging.getLogger("metering")


def record_cost(
    *,
    feature: str,
    provider: str,
    sku: str,
    quantities: dict[str, int | float],
    module: str = "",
    simulated: bool = False,
    location_id=None,
) -> CostEvent:
    """Record what one provider call cost. Unknown prices are still recorded (at zero, flagged), never skipped."""
    price = pricebook.lookup(provider, sku)
    if price is None:
        log.warning("No price for %s/%s; recording an unpriced cost event", provider, sku)
        currency, native, verified, version = "USD", 0, False, "unpriced"
    else:
        missing = set(quantities) - set(price.per_unit_micros)
        if missing:
            log.warning("Price for %s/%s has no rate for units %s", provider, sku, sorted(missing))
        native = int(
            sum(Decimal(str(q)) * price.per_unit_micros.get(unit, 0) for unit, q in quantities.items())
        )
        currency, verified, version = price.currency, price.verified, pricebook.PRICE_VERSION

    fx = pricebook.fx_to_inr(currency)
    # micros of currency -> paise: native / 1e6 * fx * 100
    paise = int((Decimal(native) * fx / Decimal(10_000)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    meta = request_meta()
    event = CostEvent.objects.create(
        tenant_id=current_tenant_id(),
        user_id=current_user_id(),
        membership_id=current_membership_id(),
        location_id=location_id,
        feature=feature,
        module=module,
        provider=provider,
        sku=sku,
        quantities=quantities,
        currency=currency,
        cost_native_micros=native,
        fx_to_inr=fx,
        cost_inr_paise=paise,
        price_version=version,
        price_verified=verified,
        simulated=simulated,
        request_id=meta.request_id if meta else "",
    )
    # The client-facing side: a paid action inside a business uses that business's credits.
    if event.tenant_id and credits.is_billable(feature):
        credits.consume(feature, quantities, cost_event=event, simulated=simulated)
    return event
