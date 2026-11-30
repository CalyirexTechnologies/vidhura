"""Catalogue changes that other modules (and the AI Manager) rely on. Every change is recorded."""

from audit.services import record

from .models import Item, ItemVariant, PriceChange


def _fmt(paise) -> str:
    return "—" if paise is None else f"₹{paise / 100:,.2f}"


def change_price(item: Item, new_paise: int, by, *, variant: ItemVariant | None = None,
                 source: str = PriceChange.Source.MANUAL) -> PriceChange:
    target = variant or item
    old = target.price_paise
    target.price_paise = new_paise
    target.save(update_fields=["price_paise", "updated_at"])
    change = PriceChange.objects.create(item=item, variant=variant, field=PriceChange.Field.PRICE, old_paise=old,
                                        new_paise=new_paise, source=source, changed_by=by)
    label = f"{item.name} ({variant.name})" if variant else item.name
    record("catalog.price_changed", entity=item, summary=f"{label}: price {_fmt(old)} → {_fmt(new_paise)} ({source})",
           before={"price_paise": old}, after={"price_paise": new_paise, "source": source})
    return change


def change_cost(item: Item, new_paise: int | None, by, *, variant: ItemVariant | None = None,
                source: str = PriceChange.Source.MANUAL) -> PriceChange:
    target = variant or item
    old = target.cost_paise
    target.cost_paise = new_paise
    target.save(update_fields=["cost_paise", "updated_at"])
    change = PriceChange.objects.create(item=item, variant=variant, field=PriceChange.Field.COST, old_paise=old,
                                        new_paise=new_paise, source=source, changed_by=by)
    record("catalog.cost_changed", entity=item, summary=f"{item.name}: cost {_fmt(old)} → {_fmt(new_paise)}",
           before={"cost_paise": old}, after={"cost_paise": new_paise})
    return change
