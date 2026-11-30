"""Checkout, payments, voids, refunds and the cash drawer. The server is the only place a bill is priced."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from access.policy import effective_permissions
from audit.services import record
from catalog.models import Item
from customers import services as customer_services
from customers.models import KhataEntry
from tenancy.models import Membership

from . import gst
from .models import BillSequence, CashShift, Order, OrderLine, Payment, Refund, SalesSettings

APPROVAL_MAX_FAILURES = 5
APPROVAL_LOCK_SECONDS = 15 * 60


TOKEN_TEMPLATES = {"cafe", "restaurant", "qsr", "bakery", "cloud_kitchen"}


def sales_settings() -> SalesSettings:
    found = SalesSettings.objects.first()
    if found:
        return found
    from core.context import current_tenant_id
    from tenancy.models import Tenant

    tenant = Tenant.objects.filter(id=current_tenant_id()).first()
    return SalesSettings.objects.create(token_numbers=bool(tenant and tenant.template in TOKEN_TEMPLATES))


TOKEN_MODES = {Order.Mode.COUNTER, Order.Mode.TAKEAWAY, Order.Mode.DELIVERY}


def assign_token(order: Order) -> None:
    """Counter and takeaway orders get the next token of the day at their location (tables don't need one)."""
    if order.token or order.resource_id or order.mode not in TOKEN_MODES or not sales_settings().token_numbers:
        return
    day_key = (timezone.localdate() - date(2000, 1, 1)).days  # a new count every day
    order.token = next_number(order.location, "tok", day_key)


def fy_start(d: date) -> int:
    """Indian financial year: April to March. 21 Nov 2026 -> 2026 (FY 2026-27)."""
    return d.year if d.month >= 4 else d.year - 1


def format_number(location, kind: str, fy: int, n: int) -> str:
    """At most 16 characters, as GST requires: IND/2627/00042 or CNIND/2627/0007."""
    prefix = "".join(ch for ch in (location.code or "B").upper() if ch.isalnum())[:5] or "B"
    years = f"{fy % 100:02d}{(fy + 1) % 100:02d}"
    return f"{prefix}/{years}/{n:05d}" if kind == "bill" else f"CN{prefix[:3]}/{years}/{n:04d}"


def next_number(location, kind: str, fy: int) -> int:
    """Gap-free: the counter row is locked for the rest of the transaction."""
    for _ in range(2):
        seq = BillSequence.objects.select_for_update().filter(location=location, kind=kind, fy_year=fy).first()
        if seq is None:
            try:
                with transaction.atomic():
                    BillSequence.objects.create(location=location, kind=kind, fy_year=fy, last_number=0)
            except IntegrityError:
                pass  # created by a parallel checkout; lock it on the next pass
            continue
        seq.last_number += 1
        seq.save(update_fields=["last_number", "updated_at"])
        return seq.last_number
    raise RuntimeError("Could not allocate a bill number")


# ---- pricing -------------------------------------------------------------------------------------------------------

@dataclass
class CartLine:
    item: Item
    variant: object
    name: str
    qty: Decimal
    unit_price_paise: int
    unit_cost_paise: int | None
    tax: gst.Line
    staff_id: object = None
    note: str = ""
    extras: dict = None


@dataclass
class PricedCart:
    lines: list[CartLine]
    totals: gst.Totals
    charges_gst: bool
    interstate: bool
    discount_paise: int
    offer: object = None
    approver: object = None
    loyalty_points: int = 0
    loyalty_paise: int = 0


def _modifiers_for(item, raw) -> tuple[list, int, int | None]:
    """Chosen add-ons: checked against the item's groups and their min/max. Returns (chosen, price, cost)."""
    groups = [link.group for link in item.modifier_links.all() if link.group.is_active]
    wanted = {str(m) for m in raw.get("modifiers") or []}
    chosen, price, cost = [], 0, 0
    for group in groups:
        picked = [m for m in group.modifiers.all() if m.is_active and str(m.id) in wanted]
        if len(picked) < group.min_select:
            raise ValidationError({"lines": f"Choose {group.name} for {item.name}."})
        if group.max_select and len(picked) > group.max_select:
            raise ValidationError({"lines": f"Choose at most {group.max_select} in {group.name}."})
        for m in picked:
            chosen.append({"id": str(m.id), "group": group.name, "name": m.name, "price_delta_paise": m.price_delta_paise})
            price += m.price_delta_paise
            cost = None if cost is None or m.cost_paise is None and m.price_delta_paise else (cost + (m.cost_paise or 0))
            wanted.discard(str(m.id))
    if wanted:
        raise ValidationError({"lines": f"That add-on isn't available for {item.name}."})
    return chosen, price, cost


def _combo_for(item, raw) -> tuple[list, int, int | None]:
    """A combo's fixed parts plus the options chosen in each group. Returns (parts, surcharge, cost)."""
    picked = {str(c["choice"]): {str(o) for o in c.get("options") or []} for c in raw.get("choices") or []}
    parts, surcharge, cost = [], 0, 0

    def part_cost(part_item, variant, qty):
        unit = variant.cost_paise if variant and variant.cost_paise is not None else part_item.cost_paise
        return None if unit is None else int(unit * Decimal(qty))

    for p in item.combo_parts.all():
        parts.append({"name": f"{p.item.name}{f' ({p.variant.name})' if p.variant_id else ''}", "qty": str(p.qty),
                      "item": str(p.item_id), "variant": str(p.variant_id) if p.variant_id else None})
        c = part_cost(p.item, p.variant, p.qty)
        cost = None if cost is None or c is None else cost + c
    for choice in item.combo_choices.all():
        options = [o for o in choice.options.all() if str(o.id) in picked.get(str(choice.id), set())]
        if len(options) != choice.choose:
            raise ValidationError({"lines": f"Choose {choice.choose} for {choice.name} in {item.name}."})
        for o in options:
            parts.append({"name": f"{o.item.name}{f' ({o.variant.name})' if o.variant_id else ''}", "qty": "1",
                          "choice": choice.name, "item": str(o.item_id),
                          "variant": str(o.variant_id) if o.variant_id else None})
            surcharge += o.surcharge_paise
            c = part_cost(o.item, o.variant, 1)
            cost = None if cost is None or c is None else cost + c
    return parts, surcharge, cost


# ---- custom amounts ----------------------------------------------------------------------------------------------------
# A bill for a free amount ("₹5,000 for ABC Company") is a line on one open-price item per business, made the first
# time it's needed. The line carries its own description (printed on the bill) and, when said, its own GST.

CUSTOM_AMOUNT_CODE = "AMOUNT"
CUSTOM_AMOUNT_NAME = "Custom amount"
_FOOD = (500, "996331", "service")  # restaurant and café service, 5%
# What a free amount usually is, by business type: (GST in basis points, SAC, kind). A shop's goods carry many rates,
# so a shop (retail, boutique, anything else) says the rate for each amount.
CUSTOM_AMOUNT_TAX = {
    "cafe": _FOOD, "restaurant": _FOOD, "qsr": _FOOD, "bakery": _FOOD, "cloud_kitchen": _FOOD,
    "salon": (500, "999721", "service"), "gym": (500, "999723", "service"), "services": (1800, "999799", "service"),
}
# "Add GST" and "without GST" on an amount line: GST on top of the amount (exclusive), the amount already includes GST
# (inclusive), or no GST on it at all.
GST_CHOICES = [("add", "GST on top of the amount"), ("included", "The amount includes GST"), ("none", "No GST")]
LINE_OWN = ("description", "gst", "tax_bp")


def _template() -> str:
    from core.context import current_tenant_id
    from tenancy.models import Tenant

    tenant = Tenant.objects.filter(id=current_tenant_id()).first()
    return tenant.template if tenant else ""


# Place of supply (IGST Act). Restaurant and catering, grooming, beauty and fitness services are supplied where they are
# performed (s.12(4)), and goods sold over the counter where they are handed over (s.10). So in these businesses a buyer
# registered in another state still pays CGST + SGST. Other services to a registered buyer follow the buyer's state
# (s.12(2)(a)), which makes them inter-state (IGST).
PERFORMED_HERE = {"cafe", "restaurant", "qsr", "bakery", "cloud_kitchen", "salon", "gym", "retail", "boutique", "kirana"}


def is_interstate(buyer_gstin: str, location) -> bool:
    return bool(buyer_gstin) and buyer_gstin[:2] != location.state_code and _template() not in PERFORMED_HERE


def custom_amount_item(tax_bp: int | None = None) -> Item:
    """This business's open-price "Custom amount" item, made on demand with the usual GST for its type."""
    item = Item.objects.filter(code=CUSTOM_AMOUNT_CODE, is_open_price=True).order_by("created_at").first()
    if item is not None:
        if not item.is_active:  # someone hid it; an amount bill was asked for, so it is on sale again
            item.is_active = True
            item.save(update_fields=["is_active", "updated_at"])
        return item
    rate, sac, kind = CUSTOM_AMOUNT_TAX.get(_template()) or (tax_bp or 0, "", Item.Kind.PRODUCT)
    item = Item.objects.create(name=CUSTOM_AMOUNT_NAME, code=CUSTOM_AMOUNT_CODE, kind=kind, price_paise=0, tax_bp=rate,
                               hsn_code=sac, is_open_price=True, position=999,
                               description="Any amount, with its own description on the bill")
    record("catalog.item_created", entity=item, summary=f"{CUSTOM_AMOUNT_NAME} added for amount bills "
                                                        f"(GST {rate / 100:g}%{f', SAC {sac}' if sac else ''})")
    return item


def _addons_paise(line) -> int:
    return sum(int(m.get("price_delta_paise") or 0) for m in (line.extras or {}).get("modifiers", []))


def _held_match(pool: list, item_id: str, price) -> object:
    """The held bill's line an open-price line continues: the same item, at the same price when one is given."""
    same = [h for h in pool if str(h.item_id) == item_id]
    pick = next((h for h in same if price and h.unit_price_paise - _addons_paise(h) == int(price)), None) or (
        same[0] if same else None)
    if pick is not None:
        pool.remove(pick)
    return pick


def resolve_lines(raw_lines: list[dict], location=None, already_on_bill=frozenset(), held_lines=None) -> list[CartLine]:
    """Price each line on the server. Items already on a held bill stay sellable even if since sold out.

    A line without an item is a custom amount (its unit_price_paise, with a description). An open-price line on a held
    bill keeps its price, description and GST when the caller doesn't send them again (the Sell screen and a payment
    re-send only the item and quantity)."""
    from catalog.models import GST_RATES_BP, LocationPrice

    if not raw_lines:
        raise ValidationError({"lines": "Add at least one item."})
    raw_lines = [dict(r) for r in raw_lines]
    custom = [r for r in raw_lines if not r.get("item")]
    if custom:
        given = next((r.get("tax_bp") for r in custom if r.get("tax_bp") is not None), None)
        amount_item = custom_amount_item(given)
        for r in custom:
            r["item"], r["_custom"] = str(amount_item.id), True
    charges_gst = location is not None and location.gst_scheme == "regular" and bool(location.gstin)
    pool = list(held_lines) if held_lines else []
    ids = [str(r["item"]) for r in raw_lines]
    items = {str(i.id): i for i in Item.objects.select_related("category").prefetch_related(
        "variants", "modifier_links__group__modifiers", "combo_parts__item", "combo_parts__variant",
        "combo_choices__options__item", "combo_choices__options__variant").filter(id__in=ids)}
    location_prices = {}
    if location is not None:
        for lp in LocationPrice.objects.filter(location=location, item_id__in=ids):
            location_prices[(str(lp.item_id), str(lp.variant_id) if lp.variant_id else None)] = lp.price_paise
    today = timezone.localdate()
    now = timezone.localtime().time()
    out = []
    for raw in raw_lines:
        item = items.get(str(raw["item"]))
        if item is None or not item.is_active:
            raise ValidationError({"lines": "One of the items is no longer on sale."})
        kept = str(item.id) in already_on_bill
        if item.sold_out_on == today and not kept:
            raise ValidationError({"lines": f"{item.name} is sold out today."})
        if item.available_from and item.available_until and not kept and not (
                item.available_from <= now <= item.available_until):
            raise ValidationError({"lines": f"{item.name} is on sale from {item.available_from:%H:%M} to "
                                            f"{item.available_until:%H:%M}."})
        active_variants = [v for v in item.variants.all() if v.is_active]
        variant = None
        if raw.get("variant"):
            variant = next((v for v in active_variants if str(v.id) == str(raw["variant"])), None)
            if variant is None:
                raise ValidationError({"lines": f"That size of {item.name} is not available."})
        elif active_variants:
            variant = active_variants[0]
        qty = Decimal(str(raw.get("qty", 1)))
        if qty <= 0:
            raise ValidationError({"lines": "Quantity must be more than zero."})
        own: dict = {}
        if item.is_open_price:
            held = _held_match(pool, str(item.id), raw.get("unit_price_paise")) if pool else None
            saved = ((held.extras or {}).get("custom") or {}) if held else {}
            price = int(raw.get("unit_price_paise") or 0) or (held.unit_price_paise - _addons_paise(held) if held else 0)
            if price <= 0:
                raise ValidationError({"lines": f"Enter a price for {item.name}."})
            for key in LINE_OWN:
                value = raw[key] if raw.get(key) is not None else saved.get(key)
                if value not in (None, ""):
                    own[key] = value
            if own.get("gst") not in (None, *(c for c, _ in GST_CHOICES)):
                raise ValidationError({"gst": "GST is add, included or none."})
            if own.get("tax_bp") is not None:
                own["tax_bp"] = int(own["tax_bp"])
                if own["tax_bp"] not in GST_RATES_BP:
                    raise ValidationError({"tax_bp": "Use a GST rate: 0, 0.25, 3, 5, 12, 18, 28 or 40%."})
            if (raw.get("_custom") and charges_gst and own.get("tax_bp") is None and own.get("gst") != "none"
                    and _template() not in CUSTOM_AMOUNT_TAX):
                raise ValidationError({"tax_bp": "Say the GST rate for this amount (0, 5, 12, 18 or 28%): goods at a "
                                                 "shop carry different rates."})
        else:
            if any(raw.get(k) not in (None, "") for k in LINE_OWN):
                raise ValidationError({"lines": f"{item.name}'s price and GST are set on the menu. Only a custom amount "
                                                "(open-price) line takes its own description or GST."})
            key = (str(item.id), str(variant.id) if variant else None)
            price = location_prices.get(key, variant.price_paise if variant else item.price_paise)
        cost = (variant.cost_paise if variant and variant.cost_paise is not None else item.cost_paise)
        name = f"{item.name} ({variant.name})" if variant else item.name
        if own.get("description"):
            name = str(own["description"]).strip() or name
        tax_bp = own.get("tax_bp", item.tax_bp)
        inclusive = {"add": False, "included": True}.get(own.get("gst"), item.inclusive)
        if own.get("gst") == "none":
            tax_bp = 0
        extras: dict = {"custom": own} if own else {}
        mods, mod_price, mod_cost = _modifiers_for(item, raw)
        if mods:
            extras["modifiers"] = mods
            price += mod_price
            cost = None if cost is None or mod_cost is None else cost + mod_cost
            name += " + " + ", ".join(m["name"] for m in mods)
        if item.is_combo:
            parts, surcharge, combo_cost = _combo_for(item, raw)
            extras["combo"] = parts
            price += surcharge
            if item.cost_paise is None:
                cost = combo_cost
        out.append(CartLine(item=item, variant=variant, name=name[:160], qty=qty, unit_price_paise=price,
                            unit_cost_paise=cost, tax=gst.Line(price, qty, tax_bp, inclusive),
                            staff_id=raw.get("staff"), note=raw.get("note", ""), extras=extras))
    return out


def _approval_key(member_id) -> str:
    return f"discount-approval-fail:{member_id}"


def check_discount(gross: int, discount: int, perms, approval: dict | None):
    """Returns the approving manager when one was needed. Cashiers are capped; above the cap a manager's PIN."""
    if discount <= 0:
        return None
    if not ({"sales.discount.give", "sales.discount.above_cap"} & set(perms)):
        raise PermissionDenied("Your role cannot give discounts.")
    cap = sales_settings().cashier_discount_cap_pct
    pct = Decimal(discount) * 100 / Decimal(gross or 1)
    if pct <= cap + Decimal("0.01") or "sales.discount.above_cap" in perms:
        return None
    if not approval or not approval.get("member_id") or not approval.get("pin"):
        raise ValidationError({"code": "discount_needs_approval",
                               "detail": f"Discounts above {cap.normalize()}% need a manager's PIN."})
    key = _approval_key(approval["member_id"])
    if cache.get(key, 0) >= APPROVAL_MAX_FAILURES:
        raise PermissionDenied("Too many wrong PINs. Try again in 15 minutes.")
    approver = (Membership.objects.select_related("role")
                .filter(id=approval["member_id"], status=Membership.Status.ACTIVE).first())
    if approver is None or not approver.pin_hash or not check_password(str(approval["pin"]), approver.pin_hash):
        cache.set(key, cache.get(key, 0) + 1, APPROVAL_LOCK_SECONDS)
        raise PermissionDenied("That manager PIN is not right.")
    from tenancy.services import enabled_modules

    if "sales.discount.above_cap" not in effective_permissions(approver.role.permissions, enabled_modules()):
        raise PermissionDenied("That person cannot approve big discounts.")
    cache.delete(key)
    return approver


def price_cart(location, raw_lines, *, perms, discount: dict | None = None, offer_code: str = "",
               buyer_gstin: str = "", approval: dict | None = None, already_on_bill=frozenset(),
               redeem_points: int = 0, customer=None, held_lines=None) -> PricedCart:
    from marketing.services import find_offer, offer_discount

    lines = resolve_lines(raw_lines, location, already_on_bill, held_lines)
    gross = sum(gst.rnd(Decimal(c.unit_price_paise) * c.qty) for c in lines)
    offer, approver, discount_paise = None, None, 0
    if offer_code and discount and discount.get("value"):
        raise ValidationError({"discount": "Use an offer code or a discount, not both."})
    if offer_code:
        offer = find_offer(offer_code, gross)
        discount_paise = offer_discount(offer, gross)
    elif discount and discount.get("value"):
        value = Decimal(str(discount["value"]))
        if discount.get("kind") == "percent":
            if value > 100:
                raise ValidationError({"discount": "A discount can't be more than 100%."})
            discount_paise = gst.rnd(Decimal(gross) * value / 100)
        else:
            discount_paise = int(value)
        discount_paise = min(discount_paise, gross)
        approver = check_discount(gross, discount_paise, perms, approval)
    loyalty_paise = 0
    if redeem_points:
        from loyalty.services import redeem_value

        loyalty_paise = redeem_value(customer, redeem_points, gross - discount_paise)
        discount_paise += loyalty_paise  # points are a discount: they lower the taxable value
    # GST is charged only by a regular-scheme location with a GSTIN on file; otherwise the bill carries no tax.
    charges_gst = location.gst_scheme == "regular" and bool(location.gstin)
    if not charges_gst and any((c.extras or {}).get("custom", {}).get("gst") == "add" for c in lines):
        raise ValidationError({"gst": f"{location.name} doesn't charge GST (no GSTIN on file, or on the composition "
                                      "scheme), so GST can't be added to this bill."})
    interstate = is_interstate(buyer_gstin, location)
    totals = gst.compute([c.tax for c in lines], discount_paise=discount_paise, charges_gst=charges_gst,
                         interstate=interstate, round_to_rupee=sales_settings().round_to_rupee)
    return PricedCart(lines, totals, charges_gst, interstate, discount_paise, offer, approver,
                      redeem_points if loyalty_paise else 0, loyalty_paise)


# ---- checkout --------------------------------------------------------------------------------------------------------

CANCEL_REASONS = {"changed_mind": "Customer changed their mind", "out_of_stock": "Out of stock",
                  "punched_wrong": "Punched in by mistake", "took_too_long": "Took too long"}
CANCEL_REASON_CHOICES = list(CANCEL_REASONS.items())


def _sent_by_item(order: Order) -> dict[tuple[str, str], Decimal]:
    """What the kitchen has been told, per (item, size), across every round."""
    out: dict[tuple[str, str], Decimal] = {}
    for ticket in order.tickets.all():
        for row in ticket.lines:
            item, variant = row["key"].split("|")[:2]
            out[(item, variant)] = out.get((item, variant), Decimal(0)) + Decimal(str(row["qty"]))
    return out


def _check_cancellations(order: Order, cart_lines, cancellations, membership) -> None:
    """Taking something off a bill after the kitchen has it needs a reason, kept on the bill."""
    sent = _sent_by_item(order)
    if not sent:
        return
    now: dict[tuple[str, str], Decimal] = {}
    for c in cart_lines:
        key = (str(c.item.id), str(c.variant.id) if c.variant else "None")
        now[key] = now.get(key, Decimal(0)) + c.qty
    given: dict[tuple[str, str], list] = {}
    for c in cancellations or []:
        given.setdefault((str(c["item"]), str(c["variant"]) if c.get("variant") else "None"), []).append(c)
    waiting = {}  # reasons given earlier for cuts the kitchen hasn't been sent yet
    for c in order.cancellations:
        if not c.get("sent"):
            k = (c["item_id"], c.get("variant_id") or "None")
            waiting[k] = waiting.get(k, Decimal(0)) + Decimal(str(c["qty"]))
    names = {str(i.id): i for i in Item.objects.filter(id__in=[k[0] for k in sent])}
    for key, sent_qty in sent.items():
        cut = sent_qty - now.get(key, Decimal(0)) - waiting.get(key, Decimal(0))
        if cut <= 0:
            continue
        reasons = given.get(key, [])
        item = names.get(key[0])
        if not reasons or any(r.get("reason") not in CANCEL_REASONS for r in reasons):
            raise ValidationError({"cancellations": f"{item.name if item else 'An item'} already went to the kitchen. "
                                                     "Say why it is being taken off."})
        reason = reasons[0]["reason"]
        order.cancellations.append({"item_id": key[0], "variant_id": None if key[1] == "None" else key[1],
                                    "name": item.name if item else "", "qty": float(cut), "reason": reason,
                                    "by": str(membership.id), "by_name": membership.user.name if membership.user_id else "",
                                    "at": timezone.now().isoformat(), "sent": False})
        if reason == "out_of_stock" and item and item.sold_out_on != timezone.localdate():
            item.sold_out_on = timezone.localdate()
            item.save(update_fields=["sold_out_on", "updated_at"])
        record("sale.line_cancelled", entity=order,
               summary=f"{cut:g} x {item.name if item else 'item'} taken off after the kitchen had it: "
                       f"{CANCEL_REASONS[reason]}")


def _line_key(line) -> str:
    """Same dish, same size, same add-ons, same note = same key, so rounds can be compared."""
    extras = line.extras or {}
    mods = ",".join(sorted(m["id"] for m in extras.get("modifiers", [])))
    combo = ",".join(sorted(p["name"] for p in extras.get("combo", [])))
    return f"{line.item_id}|{line.variant_id}|{mods}|{combo}|{line.note}"


@transaction.atomic
def send_to_kitchen(order: Order, membership):
    """Send what's new since the last round (KOT). Fewer than already sent arrives as a cancellation."""
    from .models import KitchenTicket

    if order.status != Order.Status.OPEN:
        raise ValidationError({"detail": "Only an open (held) bill can be sent to the kitchen."})
    if not order.token:
        assign_token(order)
        if order.token:
            order.save(update_fields=["token", "updated_at"])
    now_qty: dict[str, Decimal] = {}
    names: dict[str, dict] = {}
    for line in order.lines.select_related("item"):
        if line.item_id and line.item.is_open_price and line.item.code == CUSTOM_AMOUNT_CODE:
            continue  # a custom amount (an advance, a hall booking) is nothing for the kitchen to make
        key = _line_key(line)
        now_qty[key] = now_qty.get(key, Decimal(0)) + line.qty
        names[key] = {"name": line.name, "note": line.note, "extras": line.extras}
    sent: dict[str, Decimal] = {}
    for ticket in order.tickets.all():
        for row in ticket.lines:
            sent[row["key"]] = sent.get(row["key"], Decimal(0)) + Decimal(str(row["qty"]))
            names.setdefault(row["key"], {"name": row["name"], "note": row.get("note", ""), "extras": row.get("extras", {})})
    rows = []
    for key in sorted(set(now_qty) | set(sent)):
        delta = now_qty.get(key, Decimal(0)) - sent.get(key, Decimal(0))
        if delta:
            row = {"key": key, "qty": float(delta), **names[key]}
            if delta < 0:
                item, variant = key.split("|")[:2]
                why = next((c for c in order.cancellations if not c.get("sent") and c["item_id"] == item
                            and (c.get("variant_id") or "None") == variant), None)
                if why:
                    row["cancel_reason"] = CANCEL_REASONS.get(why["reason"], why["reason"])
                    why["sent"] = True
            rows.append(row)
    if not rows:
        raise ValidationError({"detail": "Nothing new to send to the kitchen."})
    start = timezone.make_aware(timezone.datetime.combine(timezone.localdate(), timezone.datetime.min.time()))
    today = KitchenTicket.objects.select_for_update().filter(location=order.location, created_at__gte=start)
    number = (max((t.number for t in today), default=0)) + 1
    ticket = KitchenTicket.objects.create(order=order, location=order.location, number=number, lines=rows,
                                          sent_by=membership)
    if any("cancel_reason" in r for r in rows):
        order.save(update_fields=["cancellations", "updated_at"])
    record("kitchen.ticket_sent", entity=order,
           summary=f"KOT {number} sent: " + ", ".join(f"{r['qty']:g} x {r['name']}" for r in rows))
    return ticket


def advance_ticket(ticket, back: bool = False):
    from .models import KitchenTicket

    flow = [KitchenTicket.Status.NEW, KitchenTicket.Status.PREPARING, KitchenTicket.Status.READY,
            KitchenTicket.Status.SERVED]
    i = flow.index(ticket.status)
    i = max(0, i - 1) if back else min(len(flow) - 1, i + 1)
    ticket.status = flow[i]
    if ticket.status == KitchenTicket.Status.READY:
        ticket.ready_at = timezone.now()
    if ticket.status == KitchenTicket.Status.SERVED:
        ticket.served_at = timezone.now()
    ticket.save()
    return ticket


def open_shift_for(location) -> CashShift | None:
    return CashShift.objects.filter(location=location, status=CashShift.Status.OPEN).first()


@transaction.atomic
def checkout(*, location, raw_lines, membership, perms, payments=(), hold=False, order: Order | None = None,
             customer_phone="", customer_name="", opt_in=None, buyer_gstin="", discount=None, offer_code="",
             approval=None, resource=None, mode=Order.Mode.COUNTER, channel=Order.Channel.COUNTER, note="",
             cancellations=None, redeem_points: int = 0, covers: int | None = None, customer_email: str = "") -> Order:
    if order is not None:
        order = Order.objects.select_for_update().get(id=order.id)  # two tills can't both take payment
    if order is not None and order.status != Order.Status.OPEN:
        raise ValidationError({"detail": "This bill is already closed."})
    already = frozenset(str(i) for i in order.lines.values_list("item_id", flat=True)) if order else frozenset()
    held_lines = list(order.lines.all()) if order else None
    if resource is not None and resource.joined_to_id:
        resource = resource.joined_to  # a table pushed together with another: one bill, on the main table
    # Paying straight away for a free table (order at the counter, then sit): the party is about to sit down,
    # so the table is taken, not cleaned. Paying at the end of a meal frees the table.
    pay_first = resource is not None and order is None and not hold and resource.status == "ready"
    customer = customer_services.find_or_create(customer_phone, customer_name, opt_in=opt_in) if customer_phone else None
    cart = price_cart(location, raw_lines, perms=perms, discount=discount, offer_code=offer_code,
                      buyer_gstin=buyer_gstin, approval=approval, already_on_bill=already,
                      redeem_points=0 if hold else redeem_points, customer=customer, held_lines=held_lines)
    t = cart.totals
    staff_ids = {str(c.staff_id) for c in cart.lines if c.staff_id}
    if staff_ids:
        from tenancy.models import Membership

        found = {str(i) for i in Membership.objects.filter(id__in=staff_ids, status=Membership.Status.ACTIVE)
                 .values_list("id", flat=True)}
        if found != staff_ids:
            raise ValidationError({"lines": "One of the team members on this bill isn't active here."})

    fields = dict(
        location=location, channel=channel, mode=mode, customer=customer,
        customer_name=customer_name or (customer.name if customer else ""),
        customer_phone=customer.phone if customer else "", buyer_gstin=buyer_gstin, resource=resource,
        covers=covers or (order.covers if order else None) or (resource.guests if resource and resource.guests else None),
        offer=cart.offer, note=note, gst_scheme=location.gst_scheme, seller_gstin=location.gstin,
        place_of_supply=buyer_gstin[:2] if cart.interstate else location.state_code, is_interstate=cart.interstate,
        gross_paise=t.gross_paise, discount_paise=t.discount_paise,
        discount_reason=" + ".join(x for x in [
            f"Offer {cart.offer.code}" if cart.offer else (discount or {}).get("reason", ""),
            f"Loyalty: {cart.loyalty_points} points (₹{cart.loyalty_paise / 100:,.0f})" if cart.loyalty_points else "",
        ] if x)[:200],
        discount_approved_by=cart.approver, taxable_paise=t.taxable_paise, cgst_paise=t.cgst_paise,
        sgst_paise=t.sgst_paise, igst_paise=t.igst_paise, round_off_paise=t.round_off_paise, total_paise=t.total_paise,
    )
    if order is None:
        order = Order.objects.create(created_by=membership, **fields)
    else:
        _check_cancellations(order, cart.lines, cancellations, membership)
        for k, v in fields.items():
            setattr(order, k, v)
        order.save()
        order.lines.all().delete()
    for pos, c in enumerate(cart.lines):
        OrderLine.objects.create(
            order=order, position=pos, item=c.item, variant=c.variant, name=c.name, kind=c.item.kind,
            hsn_code=c.item.hsn_code, qty=c.qty, unit_price_paise=c.unit_price_paise,
            unit_cost_paise=c.unit_cost_paise, tax_bp=c.tax.tax_bp if cart.charges_gst else 0,
            tax_inclusive=c.tax.inclusive, gross_paise=c.tax.gross_paise, discount_paise=c.tax.discount_paise,
            taxable_paise=c.tax.taxable_paise, tax_paise=c.tax.tax_paise, total_paise=c.tax.total_paise,
            staff_id=c.staff_id, note=c.note, extras=c.extras or {},
        )
    if resource is not None and (hold or pay_first):
        from resources.services import claim_for_bill

        claim_for_bill(resource, order.covers)
    if hold:
        record("sale.held", entity=order, summary=f"Bill held: ₹{order.total_paise / 100:,.2f}")
        return order
    udhaar = sum(int(p["amount_paise"]) for p in payments if p.get("method") == Payment.Method.UDHAAR)
    if udhaar and customer is not None:
        customer_services.check_credit(customer, udhaar, perms)
    _take_payment(order, list(payments), membership, customer, free_table=not pay_first)
    if customer is not None:
        from loyalty.services import after_payment

        after_payment(order, cart.loyalty_points, membership)
    from ads.services import count_view, pick

    count_view(pick("receipt", order.bill_seq or 0), "receipt")
    if customer_email and order.customer_id and order.customer.email != customer_email.strip().lower():
        order.customer.email = customer_email.strip().lower()  # kept even when bills aren't emailed
        order.customer.save(update_fields=["email", "updated_at"])
    auto_send_bill(order, membership)
    order.emailed = auto_email_bill(order, customer_email, membership)
    return order


# ---- a held bill, changed or paid as it stands -------------------------------------------------------------------------

def _combo_choices(line) -> list[dict]:
    """A held combo's picks (kept by name and item) back as the choice and option ids checkout takes."""
    parts = [p for p in (line.extras or {}).get("combo", []) if p.get("choice")]
    out = []
    for choice in line.item.combo_choices.all():
        picked = []
        for o in choice.options.all():
            at = next((i for i, p in enumerate(parts) if p["choice"] == choice.name and p.get("item") == str(o.item_id)
                       and (p.get("variant") or None) == (str(o.variant_id) if o.variant_id else None)), None)
            if at is not None:
                picked.append(str(o.id))
                parts.pop(at)
        out.append({"choice": str(choice.id), "options": picked})
    return out


def held_raw_lines(order: Order) -> list[dict]:
    """A held bill's lines as checkout takes them (size, add-ons, combo picks, staff, note, and an amount line's own
    price, description and GST), so the bill can be changed or paid exactly as it stands. Each carries `_line`, the
    bill line it came from."""
    out = []
    for li in order.lines.select_related("item").prefetch_related("item__combo_choices__options"):
        if li.item_id is None:
            raise ValidationError({"lines": f"{li.name} is no longer in the catalogue. Take it off the bill first."})
        extras = li.extras or {}
        raw = {"item": str(li.item_id), "variant": str(li.variant_id) if li.variant_id else None, "qty": li.qty,
               "staff": str(li.staff_id) if li.staff_id else None, "note": li.note,
               "modifiers": [m["id"] for m in extras.get("modifiers", [])], "_line": str(li.id)}
        if li.item.is_open_price:
            raw["unit_price_paise"] = li.unit_price_paise - _addons_paise(li)
            raw.update(extras.get("custom") or {})
        if li.item.is_combo and extras.get("combo"):
            raw["choices"] = _combo_choices(li)
        out.append(raw)
    return out


def _kept_discount(order: Order) -> tuple[dict | None, str]:
    """The discount a held bill already has, carried onto its next version: its offer code, else the same rupees."""
    if order.offer_id:
        return None, order.offer.code
    if order.discount_paise:
        return {"kind": "flat", "value": order.discount_paise, "reason": order.discount_reason}, ""
    return None, ""


def _held_for_change(order: Order) -> Order:
    order = Order.objects.select_for_update().get(id=order.id)
    if order.status == Order.Status.PAID:
        raise ValidationError({"detail": f"Bill {order.bill_number} is already paid. Refund it instead."})
    if order.status != Order.Status.OPEN:
        raise ValidationError({"detail": "This bill was cancelled."})
    return order


@transaction.atomic
def edit_held(order: Order, membership, perms, changes: dict) -> tuple[Order, int]:
    """Change a held bill before payment through the same re-hold the Sell screen uses (checkout with hold=True):
    its amount, a line's quantity or price, a line off or on, GST on the amount lines, the buyer. Returns the bill and
    how many waiting UPI QRs were cancelled because the total changed."""
    order = _held_for_change(order)
    if changes.get("lines"):
        raw = [dict(r) for r in changes["lines"]]
    else:
        raw = held_raw_lines(order)
        by_line = {r["_line"]: r for r in raw}
        for ch in changes.get("change") or []:
            r = by_line.get(str(ch["line"]))
            if r is None or r not in raw:
                raise ValidationError({"change": "That line isn't on this bill."})
            if ch.get("remove"):
                raw.remove(r)
                continue
            for key in ("qty", "unit_price_paise", "description"):
                if ch.get(key) is not None:
                    r[key] = ch[key]
        raw += [dict(r) for r in changes.get("add") or []]
    if not raw:
        raise ValidationError({"lines": "A bill needs at least one line. To drop the whole bill, cancel (void) it "
                                        "with a reason."})
    open_ids = {str(i) for i in Item.objects.filter(id__in=[r["item"] for r in raw if r.get("item")],
                                                    is_open_price=True).values_list("id", flat=True)}
    amounts = [r for r in raw if not r.get("item") or str(r["item"]) in open_ids]
    if changes.get("amount_paise") is not None or changes.get("description") is not None:
        if len(amounts) != 1:
            raise ValidationError({"amount_paise": "This bill has no custom amount line: change a line's quantity, or "
                                                   "add an amount." if not amounts else
                                                   f"This bill has {len(amounts)} amount lines: say which line to "
                                                   "change."})
        if changes.get("amount_paise") is not None:
            amounts[0]["unit_price_paise"] = changes["amount_paise"]
        if changes.get("description") is not None:
            amounts[0]["description"] = changes["description"]
    if changes.get("gst") or changes.get("tax_bp") is not None:
        if not amounts:
            raise ValidationError({"gst": "GST on these items is set on the menu. Only a custom amount line can have "
                                          "its GST changed."})
        for r in amounts:
            if changes.get("gst"):
                r["gst"] = changes["gst"]
            if changes.get("tax_bp") is not None:
                r["tax_bp"] = changes["tax_bp"]
    discount, offer_code = _kept_discount(order)
    before = order.total_paise
    paid_qr = order.online_payments.filter(status="paid", used=False).first()
    order = checkout(
        location=order.location, raw_lines=raw, membership=membership, perms=perms, hold=True, order=order,
        customer_phone=changes["customer_phone"] if changes.get("customer_phone") is not None else order.customer_phone,
        customer_name=changes["buyer_name"] if changes.get("buyer_name") is not None else order.customer_name,
        buyer_gstin=changes["buyer_gstin"] if changes.get("buyer_gstin") is not None else order.buyer_gstin,
        discount=discount, offer_code=offer_code, resource=order.resource, mode=order.mode, channel=order.channel,
        note=changes["note"] if changes.get("note") is not None else order.note,
        cancellations=changes.get("cancellations") or [], covers=order.covers)
    cancelled = 0
    if order.total_paise != before:
        if paid_qr is not None:
            raise ValidationError({"detail": f"₹{paid_qr.amount_paise / 100:,.2f} already came in by UPI for this "
                                             "bill. Take it as the payment first, then change the bill."})
        cancelled = order.online_payments.filter(status="pending").update(status="cancelled",
                                                                          updated_at=timezone.now())
    record("sale.held_changed", entity=order, summary=f"Held bill changed: ₹{before / 100:,.2f} → "
                                                       f"₹{order.total_paise / 100:,.2f}",
           before={"total_paise": before}, after={"total_paise": order.total_paise})
    return order, cancelled


@transaction.atomic
def pay_held(order: Order, membership, perms, payments: list[dict], *, customer_phone: str = "",
             customer_email: str = "") -> Order:
    """Take payment for a held bill exactly as it stands (the same checkout the Sell screen uses)."""
    order = _held_for_change(order)
    discount, offer_code = _kept_discount(order)
    payments = [{**p, "amount_paise": p.get("amount_paise") or order.total_paise} for p in payments]
    return checkout(location=order.location, raw_lines=held_raw_lines(order), membership=membership, perms=perms,
                    payments=payments, order=order, customer_phone=customer_phone or order.customer_phone,
                    customer_name=order.customer_name, buyer_gstin=order.buyer_gstin, discount=discount,
                    offer_code=offer_code, resource=order.resource, mode=order.mode, channel=order.channel,
                    note=order.note, covers=order.covers, customer_email=customer_email)


def _take_payment(order: Order, payments: list[dict], membership, customer, free_table: bool = True) -> None:
    allowed = set(sales_settings().payment_methods)
    total_in = sum(int(p["amount_paise"]) for p in payments)
    if total_in != order.total_paise:
        raise ValidationError({"payments": f"Payments add up to ₹{total_in / 100:,.2f}; the bill is "
                                           f"₹{order.total_paise / 100:,.2f}."})
    from .models import OnlinePayment

    online = {}
    for p in payments:
        if p.get("online_payment"):
            op = OnlinePayment.objects.select_for_update().filter(id=p["online_payment"]).first()
            if op is None or op.status != OnlinePayment.Status.PAID or op.used or op.amount_paise != int(p["amount_paise"]):
                raise ValidationError({"payments": "That UPI payment isn't confirmed for this amount yet."})
            online[str(op.id)] = op
    for p in payments:
        if p["method"] not in allowed:
            raise ValidationError({"payments": f"{p['method']} is not accepted here."})
        if int(p["amount_paise"]) <= 0:
            raise ValidationError({"payments": "Each payment must be more than zero."})
        if p["method"] == Payment.Method.UDHAAR and customer is None:
            raise ValidationError({"payments": "Add the customer's phone number to give udhaar."})
        if p.get("tendered_paise") is not None and int(p["tendered_paise"]) < int(p["amount_paise"]):
            raise ValidationError({"payments": "Cash handed over is less than the amount."})

    shift = open_shift_for(order.location)
    if shift is None and any(p["method"] == Payment.Method.CASH for p in payments):
        shift = CashShift.objects.create(location=order.location, opened_by=membership, opening_float_paise=0)
        record("drawer.opened", entity=shift, summary=f"Cash drawer opened automatically at {order.location.name}")

    now = timezone.now()
    fy = fy_start(timezone.localdate())
    seq = next_number(order.location, "bill", fy)
    order.bill_seq, order.fy_year = seq, fy
    order.bill_number = format_number(order.location, "bill", fy, seq)
    order.status, order.paid_at, order.paid_paise, order.shift = Order.Status.PAID, now, order.total_paise, shift
    assign_token(order)
    order.save()
    for p in payments:
        op = online.get(str(p.get("online_payment") or ""))
        if op is not None:
            op.used, op.order = True, order
            op.save(update_fields=["used", "order", "updated_at"])
        Payment.objects.create(order=order, method=p["method"], amount_paise=int(p["amount_paise"]),
                               tendered_paise=p.get("tendered_paise"),
                               reference=(f"UPI {op.bank_reference}" if op else p.get("reference", ""))[:60],
                               received_by=membership, shift=shift if p["method"] == Payment.Method.CASH else None)
        if p["method"] == Payment.Method.UDHAAR:
            customer_services.khata_add(customer, KhataEntry.Kind.BILL, int(p["amount_paise"]), by=membership,
                                        order=order, note=f"Bill {order.bill_number}")
    if order.offer_id:
        from marketing.services import count_use

        count_use(order.offer)
    if customer:
        customer_services.recalc(customer)
    if order.resource_id and free_table:
        _free_resource(order, membership)
    record("sale.paid", entity=order, summary=f"Bill {order.bill_number}: ₹{order.total_paise / 100:,.2f}",
           after={"total_paise": order.total_paise, "methods": [p["method"] for p in payments],
                  "discount_paise": order.discount_paise})
    from inventory.services import consume_order

    consume_order(order)  # what the bill used comes out of stock, by recipe


def _free_resource(order: Order, membership) -> None:
    """Paid and done: the table or chair goes to cleaning before the next customer (spec M26)."""
    from resources.models import Resource
    from resources.services import transition

    resource = Resource.objects.filter(id=order.resource_id).first()
    if resource and resource.status == Resource.Status.IN_USE:
        transition(resource, Resource.Status.NEEDS_CLEANING, membership, frozenset())


# ---- voids and refunds -----------------------------------------------------------------------------------------------

@transaction.atomic
def void_order(order: Order, reason: str, membership, perms) -> Order:
    if not reason.strip():
        raise ValidationError({"reason": "Say why this bill is being cancelled."})
    if order.status == Order.Status.VOID:
        raise ValidationError({"detail": "Already cancelled."})
    if order.status == Order.Status.PAID and "sales.refund.approve" not in perms:
        window = sales_settings().self_void_minutes
        own_and_fresh = (window and order.created_by_id == getattr(membership, "id", None) and order.paid_at
                         and timezone.now() - order.paid_at <= timedelta(minutes=window)
                         and not order.refunds.exclude(status=Refund.Status.REJECTED).exists())
        if not own_and_fresh:
            raise PermissionDenied(f"Ask a manager to cancel a paid bill. You can cancel your own bill within "
                                   f"{window} minutes of taking payment." if window else
                                   "Ask a manager to cancel a paid bill.")
    was_paid = order.status == Order.Status.PAID
    if not was_paid:
        # A held bill's UPI QR: one already paid must be taken as the payment first; one still waiting is withdrawn.
        paid_qr = order.online_payments.filter(status="paid", used=False).first()
        if paid_qr is not None:
            raise ValidationError({"detail": f"₹{paid_qr.amount_paise / 100:,.2f} already came in by UPI for this "
                                             "bill. Take it as the payment instead of cancelling."})
        order.online_payments.filter(status="pending").update(status="cancelled", updated_at=timezone.now())
    order.status, order.voided_at, order.voided_by, order.void_reason = Order.Status.VOID, timezone.now(), membership, reason
    order.save()
    if was_paid:
        for p in order.payments.filter(method=Payment.Method.UDHAAR):
            customer_services.khata_add(order.customer, KhataEntry.Kind.REVERSAL, -p.amount_paise, by=membership,
                                        order=order, note=f"Bill {order.bill_number} cancelled")
        if order.customer_id:
            customer_services.recalc(order.customer)
        from inventory.services import restore_order
        from loyalty.services import reverse_order

        restore_order(order)
        reverse_order(order, membership)
    # Whatever the kitchen hasn't served yet comes off the board.
    order.tickets.exclude(status__in=["served", "cancelled"]).update(status="cancelled", updated_at=timezone.now())
    record("sale.voided", entity=order, summary=f"Bill {order.bill_number or 'held'} cancelled: {reason}",
           before={"status": "paid" if was_paid else "open"}, after={"status": "void", "reason": reason})
    return order


@transaction.atomic
def _refund_lines(order: Order, wanted: list[dict]) -> tuple[list[dict], int]:
    """Refund chosen lines: each at its share of what was paid, never more than is left on that line."""
    lines = {str(li.id): li for li in order.lines.all()}
    done: dict[str, Decimal] = {}
    for r in order.refunds.exclude(status=Refund.Status.REJECTED):
        for x in r.lines or []:
            done[x["line_id"]] = done.get(x["line_id"], Decimal(0)) + Decimal(str(x["qty"]))
    out, total = [], 0
    for w in wanted:
        li = lines.get(str(w["line"]))
        qty = Decimal(str(w["qty"]))
        if li is None or qty <= 0:
            raise ValidationError({"lines": "That line isn't on this bill."})
        if qty > li.qty - done.get(str(li.id), Decimal(0)):
            raise ValidationError({"lines": f"Only {li.qty - done.get(str(li.id), Decimal(0)):g} of {li.name} "
                                             "is left to refund."})
        amount = int((Decimal(li.total_paise) * qty / li.qty).quantize(Decimal(1)))
        out.append({"line_id": str(li.id), "name": li.name, "qty": float(qty), "amount_paise": amount})
        total += amount
    return out, total


def request_refund(order: Order, amount_paise: int, method: str, reason: str, membership, perms,
                   lines: list[dict] | None = None, restock: bool = False) -> Refund:
    if order.status != Order.Status.PAID:
        raise ValidationError({"detail": "Only a paid bill can be refunded."})
    if not ({"sales.refund.request", "sales.refund.approve"} & set(perms)):
        raise PermissionDenied("Your role cannot refund.")
    refund_lines = []
    if lines:
        refund_lines, amount_paise = _refund_lines(order, lines)
    pending = order.refunds.filter(status=Refund.Status.REQUESTED).aggregate(s=Sum("amount_paise"))["s"] or 0
    if amount_paise <= 0 or amount_paise > order.total_paise - order.refunded_paise - pending:
        raise ValidationError({"amount_paise": "That is more than is left to refund on this bill."})
    if not reason.strip():
        raise ValidationError({"reason": "Say why."})
    refund = Refund.objects.create(order=order, amount_paise=amount_paise, method=method, reason=reason,
                                   requested_by=membership, lines=refund_lines, restock=restock and bool(refund_lines))
    record("sale.refund_requested", entity=order,
           summary=f"Refund of ₹{amount_paise / 100:,.2f} requested on {order.bill_number}: {reason}")
    if "sales.refund.approve" in perms:
        approve_refund(refund, membership, perms)
    return refund


@transaction.atomic
def approve_refund(refund: Refund, membership, perms) -> Refund:
    if "sales.refund.approve" not in perms:
        raise PermissionDenied("Only a manager can approve refunds.")
    if refund.status != Refund.Status.REQUESTED:
        raise ValidationError({"detail": "This refund is already decided."})
    order = Order.objects.select_for_update().get(id=refund.order_id)
    fy = fy_start(timezone.localdate())
    n = next_number(order.location, "cn", fy)
    refund.credit_note_number = format_number(order.location, "cn", fy, n)
    refund.status, refund.approved_by, refund.approved_at = Refund.Status.APPROVED, membership, timezone.now()
    if refund.method == Payment.Method.CASH:
        refund.shift = open_shift_for(order.location)
    refund.save()
    order.refunded_paise += refund.amount_paise
    order.save(update_fields=["refunded_paise", "updated_at"])
    if refund.method == Payment.Method.UDHAAR and order.customer_id:
        customer_services.khata_add(order.customer, KhataEntry.Kind.REVERSAL, -refund.amount_paise, by=membership,
                                    order=order, note=f"Credit note {refund.credit_note_number}")
    if order.customer_id:
        customer_services.recalc(order.customer)
    from loyalty.services import refund_points

    refund_points(order, refund.amount_paise, membership)
    if refund.restock and refund.lines:
        from inventory.services import restock_refund

        restock_refund(order, refund)
    record("sale.refunded", entity=order,
           summary=f"Credit note {refund.credit_note_number}: ₹{refund.amount_paise / 100:,.2f} back by {refund.method}")
    return refund


@transaction.atomic
def reject_refund(refund: Refund, membership, perms) -> Refund:
    if "sales.refund.approve" not in perms:
        raise PermissionDenied("Only a manager can decide refunds.")
    if refund.status != Refund.Status.REQUESTED:
        raise ValidationError({"detail": "This refund is already decided."})
    refund.status, refund.approved_by, refund.approved_at = Refund.Status.REJECTED, membership, timezone.now()
    refund.save()
    record("sale.refund_rejected", entity=refund.order, summary=f"Refund on {refund.order.bill_number} turned down")
    return refund


# ---- cash drawer -----------------------------------------------------------------------------------------------------

def shift_figures(shift: CashShift) -> dict:
    cash_in = Payment.objects.filter(shift=shift, method=Payment.Method.CASH,
                                     order__status=Order.Status.PAID).aggregate(s=Sum("amount_paise"))["s"] or 0
    cash_out = Refund.objects.filter(shift=shift, status=Refund.Status.APPROVED,
                                     method=Payment.Method.CASH).aggregate(s=Sum("amount_paise"))["s"] or 0
    from money.models import Expense

    petty = Expense.objects.filter(shift=shift, kind=Expense.Kind.PETTY, status=Expense.Status.APPROVED)         .aggregate(s=Sum("amount_paise"))["s"] or 0
    expected = shift.opening_float_paise + cash_in - cash_out - petty
    return {"opening_float_paise": shift.opening_float_paise, "cash_sales_paise": cash_in,
            "cash_refunds_paise": cash_out, "petty_cash_paise": petty, "expected_paise": expected}


def open_drawer(location, float_paise: int, membership) -> CashShift:
    if open_shift_for(location):
        raise ValidationError({"detail": "The drawer is already open."})
    shift = CashShift.objects.create(location=location, opened_by=membership, opening_float_paise=float_paise)
    record("drawer.opened", entity=shift, summary=f"Drawer opened at {location.name} with ₹{float_paise / 100:,.2f}")
    return shift


@transaction.atomic
def close_drawer(shift: CashShift, counted_paise: int, membership, note: str = "") -> CashShift:
    shift = CashShift.objects.select_for_update().get(id=shift.id)
    if shift.status != CashShift.Status.OPEN:
        raise ValidationError({"detail": "This drawer is already closed."})
    figures = shift_figures(shift)
    shift.expected_paise, shift.counted_paise = figures["expected_paise"], counted_paise
    shift.status, shift.closed_at, shift.closed_by, shift.note = CashShift.Status.CLOSED, timezone.now(), membership, note
    shift.save()
    diff = counted_paise - figures["expected_paise"]
    record("drawer.closed", entity=shift,
           summary=f"Drawer closed: expected ₹{figures['expected_paise'] / 100:,.2f}, counted ₹{counted_paise / 100:,.2f} "
                   f"({'+' if diff >= 0 else '−'}₹{abs(diff) / 100:,.2f})",
           after={**figures, "counted_paise": counted_paise, "difference_paise": diff})
    return shift


def to_paise(rupees) -> int:
    return int((Decimal(str(rupees)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# ---- the bill on WhatsApp --------------------------------------------------------------------------------------------

def bill_link(order) -> str:
    from django.conf import settings

    from feedback.services import link_token

    return f"{settings.WEB_URL}/b/{link_token(order)}"


def _wa_digits(phone: str) -> str:
    import re

    digits = re.sub(r"\D", "", phone or "")
    return f"91{digits}" if len(digits) == 10 else digits


def attach_customer(order: Order, phone: str, membership) -> None:
    """A number given for a paid bill with nobody on it: they become its customer, and earn their points."""
    customer = customer_services.find_or_create(phone, order.customer_name)
    order.customer, order.customer_phone = customer, customer.phone
    order.customer_name = order.customer_name or customer.name
    order.save(update_fields=["customer", "customer_phone", "customer_name", "updated_at"])
    customer_services.recalc(customer)
    from loyalty.models import Entry
    from loyalty.services import after_payment

    if not Entry.objects.filter(order=order).exists():
        after_payment(order, 0, membership)


SENT_STATUSES = ("queued", "sent", "delivered", "read")


def _send_tracked(order: Order, channel: str, to: str, membership, *, allow_unlisted: bool = False,
                  held: list | None = None) -> tuple[str, str]:
    """The bill through the customer's message log, as every other message to them: (status, what it means). WhatsApp's
    own status (queued, sent, delivered, read), or held / failed with the reason. The same words to the same number a
    moment ago (it already went on its own after payment) are that message, never a second one."""
    import logging

    from messaging import outbox
    from messaging.models import CustomerMessage

    try:
        from messaging.compose import ensure_defaults

        ensure_defaults(membership)  # the ready-made "Thank you and bill" template, named in the log
        msg = outbox.send_bill(order, channel=channel, to=to, membership=membership, allow_unlisted=allow_unlisted)
        if held is not None and outbox.held_by_allowlist(msg) and outbox.may_override(membership):
            held.append(msg)  # the owner may say "send anyway"
            return msg.status, outbox.override_note(msg)
        return msg.status, outbox.status_note(msg) or ""
    except outbox.Changed as exc:  # the same bill to the same number under two minutes ago
        earlier = (CustomerMessage.objects.filter(customer_id=order.customer_id, channel=channel,
                                                  status__in=SENT_STATUSES).order_by("-created_at").first())
        if earlier is not None:
            return earlier.status, f"It already went a moment ago. {outbox.status_note(earlier) or ''}".strip()
        return "failed", _words_of(exc)
    except ValidationError as exc:  # e.g. a number that isn't this customer's
        return "failed", _words_of(exc)
    except Exception as exc:  # noqa: BLE001 - never let a message stop the counter
        logging.getLogger("sales").warning("Couldn't send bill %s by %s: %s", order.bill_number, channel, exc)
        return "failed", "It couldn't be sent just now."


def _words_of(exc) -> str:
    detail = getattr(exc, "detail", exc)
    while isinstance(detail, dict | list):
        detail = next(iter(detail.values()), "") if isinstance(detail, dict) else (detail[0] if detail else "")
    return str(detail)[:200]


def send_bill(order: Order, phone: str, membership, *, auto: bool = False, allow_unlisted: bool = False) -> dict:
    """Send the digital bill to the customer's WhatsApp. When WhatsApp is linked it goes from the business's number,
    logged in the customer's messages with WhatsApp's own status; held back or failed, the till still gets a WhatsApp
    link with the message ready to send from this device."""
    import urllib.parse

    from messaging.service import DeliveryError, whatsapp_bills_ready
    from messaging.service import send_bill as deliver
    from tenancy.models import Tenant

    if order.status != Order.Status.PAID:
        raise ValidationError({"detail": "Only a paid bill can be sent."})
    if allow_unlisted:
        from messaging.outbox import check_override

        check_override(membership)  # only the owner, after saying yes to this number
    phone = (phone or order.customer_phone or "").strip()
    if len(_wa_digits(phone)) < 12:
        raise ValidationError({"phone": "Add the customer's 10-digit mobile number."})
    if order.customer_id is None:  # a number given after paying: they become a customer, and earn their points
        attach_customer(order, phone, membership)
    business = Tenant.objects.get(id=order.tenant_id).name
    first = (order.customer_name or (order.customer.name if order.customer_id else "") or "").split(" ")[0] or "there"
    link = bill_link(order)
    amount = f"bill {order.bill_number} for Rs {order.total_paise / 100:,.0f}"
    from messaging.billcard import caption

    text = caption(order, order.customer if order.customer_id else None, business=business, attached=False)
    sent, channel, status, note = False, "link", "", ""
    from messaging.service import wpp_live

    held: list = []
    if wpp_live():
        status, note = _send_tracked(order, "whatsapp", phone, membership, allow_unlisted=allow_unlisted, held=held)
        sent = status in SENT_STATUSES
        channel = "whatsapp" if sent else "link"
        if not sent:
            record("sale.bill_send_failed", entity=order, summary=f"Bill {order.bill_number}: {status} {note}"[:200])
    elif whatsapp_bills_ready():
        try:
            deliver(phone if phone.startswith("+") else f"+{_wa_digits(phone)}", [first, business, amount, link])
            sent, channel = True, "whatsapp"
        except DeliveryError as exc:
            if auto:
                raise
            record("sale.bill_send_failed", entity=order, summary=f"Bill {order.bill_number}: {exc}")
    record("sale.bill_sent" if sent else "sale.bill_shared", entity=order,
           summary=f"Bill {order.bill_number} {'sent on WhatsApp' if sent else 'shared'} to {phone}")
    return {"sent": sent, "channel": channel, "phone": phone, "bill_url": link, "message": text,
            "status": status, "status_note": note, **({"can_override": True} if held else {}),
            # Held back or failed: the till can still send it from this device.
            "wa_url": f"https://wa.me/{_wa_digits(phone)}?text={urllib.parse.quote(text)}"}


def auto_send_bill(order: Order, membership) -> None:
    """After payment: if the customer gave a number and WhatsApp is live, their bill goes on its own."""
    from messaging.service import whatsapp_bills_ready

    if not (order.customer_phone and sales_settings().whatsapp_bills and whatsapp_bills_ready()):
        return
    try:
        send_bill(order, order.customer_phone, membership, auto=True)
    except Exception as exc:  # never let a message stop the counter
        import logging

        logging.getLogger("sales").warning("Couldn't send bill %s on WhatsApp: %s", order.bill_number, exc)


def send_bill_email(order: Order, email: str, membership, *, auto: bool = False) -> dict:
    """The bill by email, in the shared design: items, totals, the GST split, how it was paid, and "Rate your visit"
    when the app's address is public; the bill's picture (or its PDF) attached."""
    from marketing.emailing import upsert_contact
    from messaging import email as mail
    from messaging.pdf import bill_pdf
    from tenancy.models import Tenant

    if order.status != Order.Status.PAID:
        raise ValidationError({"detail": "Only a paid bill can be sent."})
    contact = upsert_contact(email, name=order.customer_name, customer=order.customer,
                             source="bill", location=order.location,
                             opted_in=True if order.customer_id and order.customer.marketing_opt_in else None)
    if order.customer_id and not order.customer.email:
        order.customer.email = contact.email
        order.customer.save(update_fields=["email", "updated_at"])
    if order.customer_id and (order.customer.email or "").strip().lower() == contact.email.lower():
        # The customer's own message log, with its honest status (held while email isn't set up).
        status, note = _send_tracked(order, "email", contact.email, membership)
        sent = status in SENT_STATUSES
        record("sale.bill_emailed", entity=order, summary=f"Bill {order.bill_number} to {contact.email}: {status}")
        return {"sent": sent, "channel": "email" if sent else "preview" if status == "held" else "failed",
                "email": contact.email, "status": status, "status_note": note}
    from messaging import billcard, billmail

    business = Tenant.objects.get(id=order.tenant_id).name
    subject, html, text = billmail.build(order, business=business)  # the shared design: no long or private link
    png = billcard.image(order)
    files = ([(f"Bill-{order.bill_number.replace('/', '-')}.png", png, "image/png")] if png else
             [(f"Bill-{order.bill_number.replace('/', '-')}.pdf", bill_pdf(order), "application/pdf")])
    channel = mail.send(contact.email, subject, text, html, feature="email.transactional", module="sales",
                        from_name=business, attachments=files)
    record("sale.bill_emailed", entity=order, summary=f"Bill {order.bill_number} emailed to {contact.email}"
           + (" (preview: email isn't set up)" if channel == "preview" else ""))
    return {"sent": channel == "email", "channel": channel, "email": contact.email}


def auto_email_bill(order: Order, email: str, membership) -> str | None:
    """Email the bill after payment when asked. Returns "email", "preview", "failed" or None (not emailed)."""
    if not (email and sales_settings().email_bills):
        return None
    try:
        return send_bill_email(order, email, membership, auto=True)["channel"]
    except Exception as exc:  # never let an email stop the counter
        import logging

        logging.getLogger("sales").warning("Couldn't email bill %s: %s", order.bill_number, exc)
        return "failed"
