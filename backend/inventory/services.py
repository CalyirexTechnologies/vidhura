"""Stock: what is on hand, what sales used, what to reorder, purchases, supplier dues, counts and wastage."""

import base64
import logging
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from urllib.parse import quote

from django.db import IntegrityError, transaction
from django.db.models import Max, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record

from .models import (
    CountLine,
    Movement,
    Purchase,
    PurchaseLine,
    PurchaseOrder,
    PurchaseOrderLine,
    RecipeLine,
    StockCount,
    StockItem,
    Supplier,
    SupplierEntry,
)

log = logging.getLogger(__name__)
ZERO = Decimal(0)
USAGE_DAYS = 14


def _rupees(paise) -> str:
    return f"₹{(paise or 0) / 100:,.0f}"


def _q(value) -> str:
    """A quantity for people: 2.5, 12, 0.25 (no trailing zeros)."""
    d = Decimal(value).quantize(Decimal("0.001"), ROUND_HALF_UP).normalize()
    return f"{d:f}"


def _n(value):
    """A Decimal quantity as a plain JSON number (3 decimals), or None."""
    return None if value is None else float(Decimal(value).quantize(Decimal("0.001"), ROUND_HALF_UP))


def _scope(qs, location_ids):
    return qs if location_ids is None else qs.filter(location_id__in=location_ids)


# ---- on hand, usage and levels ------------------------------------------------------------------------------------------

def on_hand(location_ids=None, item_ids=None) -> dict[str, Decimal]:
    qs = _scope(Movement.objects.all(), location_ids)
    if item_ids is not None:
        qs = qs.filter(stock_item_id__in=item_ids)
    return {str(r["stock_item_id"]): r["q"] for r in qs.values("stock_item_id").annotate(q=Sum("qty"))}


def usage_per_day(location_ids=None, days: int = USAGE_DAYS) -> dict[str, Decimal]:
    """Average used a day over recent days: sales (less reversals) and wastage."""
    since = timezone.now() - timedelta(days=days)
    qs = _scope(Movement.objects.filter(at__gte=since, kind__in=["sale", "sale_reversal", "wastage"]), location_ids)
    return {str(r["stock_item_id"]): max(ZERO, -r["q"]) / days
            for r in qs.values("stock_item_id").annotate(q=Sum("qty"))}


def _round_to_pack(qty: Decimal, pack: Decimal) -> Decimal:
    if qty <= 0:
        return ZERO
    pack = pack if pack and pack > 0 else Decimal(1)
    return (qty / pack).to_integral_value(ROUND_CEILING) * pack


def levels(location_ids=None) -> list[dict]:
    """Every active stock item with on hand, days left, its state and how much to reorder."""
    have = on_hand(location_ids)
    use = usage_per_day(location_ids)
    rows = []
    for s in StockItem.objects.filter(is_active=True).select_related("supplier"):
        qty = have.get(str(s.id), ZERO)
        per_day = use.get(str(s.id), ZERO)
        lead = s.supplier.lead_days if s.supplier_id else 1
        # Keep enough for the delivery wait plus a few days, the way a careful owner would.
        suggested_par = _round_to_pack(per_day * (lead + 3), s.pack_size) if per_day else None
        par = s.par_level if s.par_level is not None else suggested_par
        warn = s.warn_level if s.warn_level is not None else (par * Decimal("0.4") if par else None)
        if qty <= 0 and (par or per_day):
            state = "out"
        elif par is None:
            state = "unset"
        elif warn is not None and qty <= warn:
            state = "low"
        else:
            state = "ok"
        reorder = _round_to_pack(par - qty, s.pack_size) if par and state in ("out", "low") else ZERO
        cost = s.cost_per_unit_paise
        rows.append({
            "id": str(s.id), "name": s.name, "kind": s.kind, "unit": s.unit, "group": s.group,
            "on_hand": _n(max(qty, ZERO)), "unrecorded": _n(-qty) if qty < 0 else 0, "use_per_day": _n(per_day),
            "days_left": round(float(qty / per_day), 1) if per_day and qty > 0 else (0 if per_day else None),
            "par_level": _n(s.par_level), "suggested_par": _n(suggested_par), "warn_level": _n(warn), "state": state,
            "reorder_qty": _n(reorder), "pack_size": _n(s.pack_size), "pack_name": s.pack_name,
            "cost_per_unit_paise": round(float(cost), 2) if cost is not None else None,
            "value_paise": int(qty * cost) if cost is not None and qty > 0 else 0,
            "reorder_cost_paise": int(reorder * cost) if cost is not None and reorder else None,
            "supplier": str(s.supplier_id) if s.supplier_id else None,
            "supplier_name": s.supplier.name if s.supplier_id else "",
        })
    order = {"out": 0, "low": 1, "ok": 2, "unset": 3}
    return sorted(rows, key=lambda r: (order[r["state"]], r["group"], r["name"]))


# ---- recipes, costs and sales ------------------------------------------------------------------------------------------

def _recipes(item_ids) -> dict[tuple[str, str | None], list[RecipeLine]]:
    out: dict = defaultdict(list)
    for r in RecipeLine.objects.filter(item_id__in=item_ids).select_related("stock_item"):
        out[(str(r.item_id), str(r.variant_id) if r.variant_id else None)].append(r)
    return out


def _lines_for(recipes, item_id, variant_id) -> list[RecipeLine]:
    item_id, variant_id = str(item_id), (str(variant_id) if variant_id else None)
    return recipes.get((item_id, variant_id)) or recipes.get((item_id, None)) or []


def recipe_cost(lines: list[RecipeLine]) -> int | None:
    if not lines or any(r.stock_item.cost_per_unit_paise is None for r in lines):
        return None
    return int(sum((r.qty * r.stock_item.cost_per_unit_paise for r in lines), ZERO).quantize(Decimal(1), ROUND_HALF_UP))


def sync_item_costs(item_ids, membership=None) -> list[dict]:
    """Menu items with a recipe cost what their recipe costs. Returns the costs that changed."""
    from catalog.models import Item, PriceChange
    from catalog.services import change_cost

    recipes = _recipes(item_ids)
    changed = []
    for item in Item.objects.filter(id__in=item_ids).prefetch_related("variants"):
        targets = [(v, _lines_for(recipes, item.id, v.id)) for v in item.variants.all() if v.is_active]
        if (str(item.id), None) in recipes:
            targets.append((None, recipes[(str(item.id), None)]))
        for variant, lines in targets:
            new = recipe_cost(lines)
            old = (variant or item).cost_paise
            if new is None or new == old:
                continue
            change_cost(item, new, membership, variant=variant, source=PriceChange.Source.RECIPE)
            changed.append({"item": f"{item.name}{f' ({variant.name})' if variant else ''}", "old_paise": old,
                            "new_paise": new})
    return changed


def consume_order(order) -> int:
    """Take what a paid bill used out of stock, by recipe. Safe to call twice. Never stops a sale."""
    try:
        with transaction.atomic():
            if Movement.objects.filter(order=order, kind=Movement.Kind.SALE).exists():
                return 0
            needs: dict[str, Decimal] = defaultdict(Decimal)
            lines = list(order.lines.all())
            parts_of = []
            for line in lines:
                combo = [p for p in (line.extras or {}).get("combo") or [] if p.get("item")]
                if combo:  # a combo uses its parts' recipes, never one of its own
                    parts_of += [(p["item"], p.get("variant"), Decimal(str(p.get("qty") or 1)) * line.qty)
                                 for p in combo]
                elif line.item_id:
                    parts_of.append((line.item_id, line.variant_id, line.qty))
            recipes = _recipes({str(i) for i, _, _ in parts_of})
            for item_id, variant_id, qty in parts_of:
                for r in _lines_for(recipes, item_id, variant_id):
                    needs[str(r.stock_item_id)] += r.qty * qty
            if not needs:
                return 0
            costs = dict(StockItem.objects.filter(id__in=list(needs)).values_list("id", "cost_per_unit_paise"))
            Movement.objects.bulk_create([
                Movement(tenant_id=order.tenant_id, location_id=order.location_id, stock_item_id=sid, kind=Movement.Kind.SALE, qty=-q,
                         unit_cost_paise=costs.get(sid) or costs.get(_uuid(sid)), order=order,
                         at=order.paid_at or timezone.now())
                for sid, q in needs.items() if q > 0])
            return len(needs)
    except Exception:  # stock must never block taking money
        log.exception("Stock deduction failed for order %s", order.id)
        return 0


def _uuid(value):
    import uuid

    return uuid.UUID(str(value))


def restore_order(order) -> None:
    """A cancelled bill puts back what it used."""
    used = Movement.objects.filter(order=order, kind__in=[Movement.Kind.SALE, Movement.Kind.SALE_REVERSAL]) \
        .values("stock_item_id", "location_id").annotate(q=Sum("qty"))
    Movement.objects.bulk_create([
        Movement(tenant_id=order.tenant_id, location_id=r["location_id"], stock_item_id=r["stock_item_id"], kind=Movement.Kind.SALE_REVERSAL,
                 qty=-r["q"], order=order, at=timezone.now(), note="Bill cancelled")
        for r in used if r["q"] < 0])


def restock_refund(order, refund) -> None:
    """Refunded items that can be sold again go back on the shelf, by recipe."""
    from sales.models import OrderLine

    lines = {str(li.id): li for li in OrderLine.objects.filter(order=order)}
    parts = []
    for x in refund.lines or []:
        li = lines.get(x["line_id"])
        if li is None or not li.item_id:
            continue
        qty = Decimal(str(x["qty"]))
        combo = [p for p in (li.extras or {}).get("combo") or [] if p.get("item")]
        if combo:
            parts += [(p["item"], p.get("variant"), Decimal(str(p.get("qty") or 1)) * qty) for p in combo]
        else:
            parts.append((li.item_id, li.variant_id, qty))
    recipes = _recipes({str(i) for i, _, _ in parts})
    back: dict[str, Decimal] = defaultdict(Decimal)
    for item_id, variant_id, qty in parts:
        for r in _lines_for(recipes, item_id, variant_id):
            back[str(r.stock_item_id)] += r.qty * qty
    Movement.objects.bulk_create([
        Movement(tenant_id=order.tenant_id, location_id=order.location_id, stock_item_id=sid,
                 kind=Movement.Kind.SALE_REVERSAL, qty=q, order=order, at=timezone.now(),
                 note=f"Refund {refund.credit_note_number}") for sid, q in back.items() if q > 0])


# ---- purchases ----------------------------------------------------------------------------------------------------------

def _need(perms, code, message):
    if code not in perms:
        raise PermissionDenied(message)


def save_purchase(data: dict, lines: list[dict], membership, purchase: Purchase | None = None) -> Purchase:
    if not lines:
        raise ValidationError({"lines": "Add at least one item."})
    if purchase is not None and purchase.status != Purchase.Status.DRAFT:
        raise ValidationError({"detail": "Only a draft can be changed."})
    if purchase is None:
        purchase = Purchase(created_by=membership)
    for k, v in data.items():
        setattr(purchase, k, v)
    if purchase.supplier_id and purchase.invoice_number and Purchase.objects.filter(
            supplier_id=purchase.supplier_id, invoice_number=purchase.invoice_number).exclude(
            status=Purchase.Status.REVERSED).exclude(id=purchase.id).exists():
        raise ValidationError({"invoice_number": "This supplier's invoice is already entered."})
    purchase.subtotal_paise = sum(int(ln["amount_paise"]) for ln in lines)
    purchase.gst_paise = sum(int(ln.get("gst_paise") or 0) for ln in lines)
    purchase.total_paise = purchase.subtotal_paise + purchase.gst_paise
    purchase.save()
    purchase.lines.all().delete()
    for ln in lines:
        if Decimal(str(ln["qty"])) <= 0:
            raise ValidationError({"lines": "Each quantity must be more than zero."})
        PurchaseLine.objects.create(purchase=purchase, stock_item=ln["stock_item"], qty=ln["qty"],
                                    amount_paise=int(ln["amount_paise"]), gst_paise=int(ln.get("gst_paise") or 0),
                                    expiry_on=ln.get("expiry_on"))
    return purchase


def post_purchase(purchase: Purchase, membership, perms) -> dict:
    """Stock in, latest costs set, recipe costs updated, and the supplier's invoice added to what is owed."""
    _need(perms, "inventory.stock.manage", "Your role can't post purchases.")
    if purchase.status != Purchase.Status.DRAFT:
        raise ValidationError({"detail": "This purchase is already posted."})
    if purchase.supplier_id and purchase.invoice_number and Purchase.objects.filter(
            supplier_id=purchase.supplier_id, invoice_number=purchase.invoice_number,
            status=Purchase.Status.POSTED).exclude(id=purchase.id).exists():
        raise ValidationError({"invoice_number": "This supplier's invoice is already entered."})
    now = timezone.now()
    cost_changes, touched = [], set()
    for ln in purchase.lines.select_related("stock_item"):
        if ln.expiry_on is None and ln.stock_item.shelf_life_days:
            ln.expiry_on = purchase.invoice_date + timedelta(days=ln.stock_item.shelf_life_days)
            ln.save(update_fields=["expiry_on", "updated_at"])
        unit = (Decimal(ln.amount_paise) / ln.qty).quantize(Decimal("0.0001"))
        Movement.objects.create(location_id=purchase.location_id, stock_item=ln.stock_item,
                                kind=Movement.Kind.PURCHASE, qty=ln.qty, unit_cost_paise=unit, purchase=purchase,
                                created_by=membership, at=now)
        s = ln.stock_item
        old = s.cost_per_unit_paise
        if old is None or abs(unit - old) >= Decimal("0.01"):
            s.cost_per_unit_paise = unit
            s.save(update_fields=["cost_per_unit_paise", "updated_at"])
            touched.add(s.id)
            if old:
                cost_changes.append({"stock_item": s.name, "unit": s.unit, "old_paise": round(float(old), 2),
                                     "new_paise": round(float(unit), 2),
                                     "change_pct": round(float((unit - old) * 100 / old), 1)})
    purchase.status, purchase.posted_at, purchase.posted_by = Purchase.Status.POSTED, now, membership
    purchase.save(update_fields=["status", "posted_at", "posted_by", "updated_at"])
    if purchase.supplier_id and purchase.total_paise > 0:
        SupplierEntry.objects.create(supplier_id=purchase.supplier_id, kind=SupplierEntry.Kind.INVOICE,
                                     amount_paise=purchase.total_paise, on=purchase.invoice_date, purchase=purchase,
                                     reference=purchase.invoice_number, created_by=membership)
    if purchase.order_id:
        _settle_order(purchase.order)
    _purchase_expense(purchase, membership)
    item_ids = set(RecipeLine.objects.filter(stock_item_id__in=touched).values_list("item_id", flat=True))
    item_changes = sync_item_costs(item_ids, membership) if item_ids else []
    record("inventory.purchase_posted", entity=purchase,
           summary=f"Purchase {purchase.invoice_number or ''} posted: {_rupees(purchase.total_paise)}"
                   f"{f' from {purchase.supplier.name}' if purchase.supplier_id else ''}",
           after={"total_paise": purchase.total_paise, "cost_changes": len(cost_changes)})
    return {"cost_changes": cost_changes, "item_cost_changes": item_changes}


def reverse_purchase(purchase: Purchase, reason: str, membership, perms) -> Purchase:
    _need(perms, "inventory.po.approve", "Only the owner can reverse a posted purchase.")
    if purchase.status != Purchase.Status.POSTED:
        raise ValidationError({"detail": "Only a posted purchase can be reversed."})
    if not reason.strip():
        raise ValidationError({"reason": "Say why."})
    now = timezone.now()
    for ln in purchase.lines.all():
        Movement.objects.create(location_id=purchase.location_id, stock_item_id=ln.stock_item_id,
                                kind=Movement.Kind.PURCHASE_REVERSAL, qty=-ln.qty, purchase=purchase,
                                created_by=membership, at=now, note=reason[:200])
    if purchase.supplier_id and purchase.total_paise > 0:
        SupplierEntry.objects.create(supplier_id=purchase.supplier_id, kind=SupplierEntry.Kind.REVERSAL,
                                     amount_paise=-purchase.total_paise, on=timezone.localdate(), purchase=purchase,
                                     note=reason[:200], created_by=membership)
    from money.models import Expense

    for e in Expense.objects.filter(source=Expense.Source.PURCHASE, source_ref=str(purchase.id)).exclude(status="void"):
        e.status, e.void_reason = Expense.Status.VOID, f"Purchase reversed: {reason}"[:200]
        e.save(update_fields=["status", "void_reason", "updated_at"])
    if purchase.order_id:
        po = PurchaseOrder.objects.get(id=purchase.order_id)
        po.status = PurchaseOrder.Status.PART if po.purchases.filter(status=Purchase.Status.POSTED).exclude(
            id=purchase.id).exists() else PurchaseOrder.Status.SENT
        po.save(update_fields=["status", "updated_at"])
    purchase.status, purchase.reversed_at, purchase.reverse_reason = Purchase.Status.REVERSED, now, reason[:200]
    purchase.save(update_fields=["status", "reversed_at", "reverse_reason", "updated_at"])
    record("inventory.purchase_reversed", entity=purchase, summary=f"Purchase reversed: {reason}")
    return purchase


def _purchase_expense(purchase: Purchase, membership) -> None:
    """A posted purchase shows in Expenses under supplies (profit counts it once, as cost of goods)."""
    from money.models import Expense, ExpenseCategory

    if purchase.total_paise <= 0:
        return
    groups = {ln.stock_item.kind for ln in purchase.lines.select_related("stock_item")}
    main = "packaging" if groups == {"consumable"} and all(
        (ln.stock_item.group or "").lower().startswith("pack") for ln in purchase.lines.select_related("stock_item")) \
        else "supplies"
    category = ExpenseCategory.objects.filter(main=main, is_active=True).first()
    if category is None:
        return
    Expense.objects.create(
        location_id=purchase.location_id, category=category, kind=Expense.Kind.BILL, status=Expense.Status.APPROVED,
        spent_on=purchase.invoice_date, amount_paise=purchase.total_paise, gst_paise=purchase.gst_paise,
        vendor=purchase.supplier.name if purchase.supplier_id else "", bill_number=purchase.invoice_number,
        vendor_gstin=purchase.supplier.gstin if purchase.supplier_id else "", paid_by=Expense.PaidBy.BANK,
        note=f"Stock purchase ({purchase.lines.count()} items)", created_by=membership, decided_by=membership,
        decided_at=timezone.now(), source=Expense.Source.PURCHASE, source_ref=str(purchase.id))


# ---- purchase orders ----------------------------------------------------------------------------------------------------

def suggestions(location_ids=None) -> list[dict]:
    """What to order now, grouped by supplier: everything out or low, rounded up to whole packs."""
    groups: dict = {}
    on_order: dict[str, Decimal] = defaultdict(Decimal)
    open_lines = PurchaseOrderLine.objects.filter(order__status__in=["draft", "sent", "part"])
    if location_ids is not None:
        open_lines = open_lines.filter(order__location_id__in=location_ids)
    for ln in open_lines:
        on_order[str(ln.stock_item_id)] += ln.qty
    for r in levels(location_ids):
        if r["reorder_qty"] <= 0:
            continue
        if on_order.get(r["id"]):
            left = Decimal(str(r["reorder_qty"])) - on_order[r["id"]]
            if left <= 0:
                continue
            r = {**r, "reorder_qty": _n(left), "reorder_cost_paise": int(left * Decimal(str(r["cost_per_unit_paise"])))
                 if r["cost_per_unit_paise"] is not None else None}
        key = r["supplier"] or ""
        g = groups.setdefault(key, {"supplier": r["supplier"], "supplier_name": r["supplier_name"] or "No supplier set",
                                    "lines": [], "total_paise": 0})
        g["lines"].append({"stock_item": r["id"], "name": r["name"], "unit": r["unit"], "qty": r["reorder_qty"],
                           "state": r["state"], "days_left": r["days_left"], "pack_name": r["pack_name"],
                           "cost_paise": r["reorder_cost_paise"]})
        g["total_paise"] += r["reorder_cost_paise"] or 0
    return sorted(groups.values(), key=lambda g: (g["supplier"] is None, -len(g["lines"])))


def create_order(supplier: Supplier, location, lines: list[dict], membership, note: str = "",
                 expected_on=None) -> PurchaseOrder:
    if not lines:
        raise ValidationError({"lines": "Add at least one item."})
    for _ in range(3):
        try:
            with transaction.atomic():
                number = (PurchaseOrder.objects.aggregate(n=Max("number"))["n"] or 1000) + 1
                po = PurchaseOrder.objects.create(number=number, supplier=supplier, location=location, note=note,
                                                  expected_on=expected_on or next_delivery(supplier)["date"],
                                                  created_by=membership)
                break
        except IntegrityError:
            continue
    else:
        raise ValidationError({"detail": "Couldn't number the order; try again."})
    costs = dict(StockItem.objects.filter(id__in=[ln["stock_item"].id if hasattr(ln["stock_item"], "id")
                                                  else ln["stock_item"] for ln in lines])
                 .values_list("id", "cost_per_unit_paise"))
    for ln in lines:
        sid = ln["stock_item"].id if hasattr(ln["stock_item"], "id") else _uuid(ln["stock_item"])
        qty = Decimal(str(ln["qty"]))
        if qty <= 0:
            raise ValidationError({"lines": "Each quantity must be more than zero."})
        cost = costs.get(sid)
        PurchaseOrderLine.objects.create(order=po, stock_item_id=sid, qty=qty,
                                         expected_cost_paise=int(qty * cost) if cost is not None else None)
    record("inventory.po_created", entity=po, summary=f"Purchase order #{po.number} for {supplier.name}")
    return po


def next_delivery(supplier: Supplier, now=None) -> dict:
    """When an order placed now would arrive: after the lead time, on one of their delivery days, and only if
    placed before their cut-off today."""
    now = timezone.localtime(now) if now else timezone.localtime()
    start = now.date() + timedelta(days=1 if supplier.order_cutoff and now.time() > supplier.order_cutoff else 0)
    earliest = start + timedelta(days=supplier.lead_days or 1)
    days = supplier.delivery_days or []
    d = earliest
    for _ in range(14):
        if not days or d.weekday() in days:
            break
        d += timedelta(days=1)
    order_by = None
    if supplier.order_cutoff:
        order_by = f"{start.isoformat()}T{supplier.order_cutoff.strftime('%H:%M')}"
    return {"date": d, "order_by": order_by}


def order_message(po: PurchaseOrder) -> str:
    tenant = po.tenant
    lines = []
    for ln in po.lines.select_related("stock_item"):
        s = ln.stock_item
        packs = ""
        if s.pack_name and s.pack_size:
            packs = f" ({_q(ln.qty / s.pack_size)} x {s.pack_name})"
        lines.append(f"- {s.name}: {_q(ln.qty)} {s.get_unit_display()}{packs}")
    when = f"\nPlease deliver by {po.expected_on:%a %d %b}." if po.expected_on else ""
    return (f"Hello {po.supplier.name}, here is order #{po.number} from {tenant.name if tenant else 'us'}"
            f" ({po.location.name}):\n" + "\n".join(lines) + when + (f"\n{po.note}" if po.note else "") +
            "\nPlease confirm. Thank you.")


def whatsapp_link(po: PurchaseOrder) -> str:
    digits = "".join(ch for ch in po.supplier.phone if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return f"https://wa.me/{digits}?text={quote(order_message(po))}" if digits else ""


def still_due(po: PurchaseOrder) -> dict[str, Decimal]:
    """Per stock item: ordered minus what posted purchases against this order already brought."""
    due = defaultdict(Decimal)
    for ln in po.lines.all():
        due[str(ln.stock_item_id)] += ln.qty
    for ln in PurchaseLine.objects.filter(purchase__order=po, purchase__status=Purchase.Status.POSTED):
        due[str(ln.stock_item_id)] -= ln.qty
    return {k: v for k, v in due.items() if v > 0}


def _settle_order(po: PurchaseOrder) -> None:
    po.status = PurchaseOrder.Status.PART if still_due(po) else PurchaseOrder.Status.RECEIVED
    po.save(update_fields=["status", "updated_at"])


def receive_order(po: PurchaseOrder, membership, arrived: list[dict] | None = None) -> Purchase:
    """Goods arrived (all of them, or what came): a purchase to check against the invoice and post."""
    if po.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.SENT, PurchaseOrder.Status.PART):
        raise ValidationError({"detail": "This order is already received or cancelled."})
    existing = po.purchases.filter(status=Purchase.Status.DRAFT).first()
    if existing:
        return existing
    due = still_due(po)
    if arrived:
        got = {str(a["stock_item"]): Decimal(str(a["qty"])) for a in arrived}
        if any(k not in due or q > due[k] for k, q in got.items() if q > 0):
            raise ValidationError({"lines": "That's more than is still due on this order."})
        due = {k: q for k, q in got.items() if q > 0}
    if not due:
        raise ValidationError({"detail": "Nothing is still due on this order."})
    costs = {str(ln.stock_item_id): (Decimal(ln.expected_cost_paise or 0) / ln.qty if ln.qty else 0)
             for ln in po.lines.all()}
    items = {str(s.id): s for s in StockItem.objects.filter(id__in=list(due))}
    lines = [{"stock_item": items[k], "qty": q, "amount_paise": int(q * costs.get(k, 0))} for k, q in due.items()]
    return save_purchase({"location": po.location, "supplier": po.supplier, "order": po,
                          "invoice_date": timezone.localdate()}, lines, membership)


# ---- wastage and counts -------------------------------------------------------------------------------------------------

def record_wastage(location, stock_item: StockItem, qty, reason: str, note: str, membership) -> Movement:
    qty = Decimal(str(qty))
    if qty <= 0:
        raise ValidationError({"qty": "How much was wasted?"})
    m = Movement.objects.create(location=location, stock_item=stock_item, kind=Movement.Kind.WASTAGE, qty=-qty,
                                unit_cost_paise=stock_item.cost_per_unit_paise, reason=reason, note=note,
                                created_by=membership, at=timezone.now())
    value = int(qty * stock_item.cost_per_unit_paise) if stock_item.cost_per_unit_paise is not None else None
    record("inventory.wastage", entity=m, summary=f"Wasted {_q(qty)} {stock_item.get_unit_display()} of "
                                                  f"{stock_item.name} ({m.get_reason_display()})"
                                                  f"{f', {_rupees(value)}' if value else ''}")
    return m


def start_count(location, membership, item_ids=None, note: str = "") -> StockCount:
    items = StockItem.objects.filter(is_active=True)
    if item_ids:
        items = items.filter(id__in=item_ids)
    count = StockCount.objects.create(location=location, full=not item_ids, note=note, started_by=membership)
    CountLine.objects.bulk_create([CountLine(tenant_id=count.tenant_id, count=count, stock_item=s) for s in items])
    return count


def save_count(count: StockCount, entries: list[dict]) -> StockCount:
    if count.status != StockCount.Status.OPEN:
        raise ValidationError({"detail": "This count is finished."})
    by_item = {str(ln.stock_item_id): ln for ln in count.lines.all()}
    for e in entries:
        ln = by_item.get(str(e["stock_item"]))
        if ln is None:
            continue
        ln.counted = e.get("counted")
        ln.reason = e.get("reason", ln.reason)
        ln.save(update_fields=["counted", "reason", "updated_at"])
    return count


def finish_count(count: StockCount, membership) -> dict:
    """What was counted is the truth: the difference from the books goes in as a count adjustment."""
    if count.status != StockCount.Status.OPEN:
        raise ValidationError({"detail": "This count is finished."})
    lines = list(count.lines.select_related("stock_item").filter(counted__isnull=False))
    if not lines:
        raise ValidationError({"detail": "Count at least one item first."})
    book = on_hand([count.location_id], [ln.stock_item_id for ln in lines])
    now = timezone.now()
    variance = []
    for ln in lines:
        ln.book = book.get(str(ln.stock_item_id), ZERO)
        ln.save(update_fields=["book", "updated_at"])
        diff = ln.counted - ln.book
        if diff == 0:
            continue
        cost = ln.stock_item.cost_per_unit_paise
        Movement.objects.create(location_id=count.location_id, stock_item=ln.stock_item, kind=Movement.Kind.COUNT,
                                qty=diff, unit_cost_paise=cost, count=count, note=ln.reason, created_by=membership,
                                at=now)
        variance.append({"stock_item": ln.stock_item.name, "unit": ln.stock_item.unit, "book": _n(ln.book),
                         "counted": _n(ln.counted), "difference": _n(diff),
                         "value_paise": int(diff * cost) if cost is not None else None, "reason": ln.reason})
    count.status, count.finished_at, count.finished_by = StockCount.Status.DONE, now, membership
    count.save(update_fields=["status", "finished_at", "finished_by", "updated_at"])
    lost = sum(v["value_paise"] or 0 for v in variance if v["difference"] < 0)
    record("inventory.count_finished", entity=count,
           summary=f"Stock count: {len(lines)} items, {len(variance)} different"
                   f"{f', {_rupees(-lost)} short' if lost else ''}")
    return {"counted": len(lines), "variance": variance, "short_value_paise": -lost}


# ---- suppliers ----------------------------------------------------------------------------------------------------------

def supplier_balances() -> list[dict]:
    """What is owed to each supplier, and since when it is due (invoices paid oldest first)."""
    today = timezone.localdate()
    out = []
    for s in Supplier.objects.filter(is_active=True):
        entries = list(s.entries.order_by("on", "created_at"))
        balance = sum(e.amount_paise for e in entries)
        paid = -sum(e.amount_paise for e in entries if e.amount_paise < 0)
        due_on = None
        for e in (e for e in entries if e.amount_paise > 0):
            if paid >= e.amount_paise:
                paid -= e.amount_paise
                continue
            due_on = e.on + timedelta(days=s.credit_days)
            break
        out.append({"id": str(s.id), "name": s.name, "phone": s.phone, "balance_paise": balance,
                    "credit_days": s.credit_days, "due_on": due_on if balance > 0 else None,
                    "overdue_days": (today - due_on).days if balance > 0 and due_on and due_on < today else 0})
    return sorted(out, key=lambda r: (-r["overdue_days"], -r["balance_paise"]))


def pay_supplier(supplier: Supplier, amount_paise: int, method: str, reference: str, note: str,
                 membership) -> SupplierEntry:
    if amount_paise <= 0:
        raise ValidationError({"amount_paise": "Enter the amount paid."})
    with transaction.atomic():
        Supplier.objects.select_for_update().filter(id=supplier.id).first()
        entry = SupplierEntry.objects.create(supplier=supplier, kind=SupplierEntry.Kind.PAYMENT,
                                             amount_paise=-amount_paise, on=timezone.localdate(), method=method,
                                             reference=reference, note=note, created_by=membership)
    record("inventory.supplier_paid", entity=entry, summary=f"Paid {supplier.name} {_rupees(amount_paise)} by {method}")
    return entry


# ---- what the AI reads --------------------------------------------------------------------------------------------------

def expiring(days: int = 3, location_ids=None) -> list[dict]:
    """Stock that expires within `days`, assuming the oldest batch is used first (what's left is the newest)."""
    today = timezone.localdate()
    have = on_hand(location_ids)
    batches = PurchaseLine.objects.filter(purchase__status=Purchase.Status.POSTED, expiry_on__isnull=False)
    if location_ids is not None:
        batches = batches.filter(purchase__location_id__in=location_ids)
    by_item: dict[str, list] = defaultdict(list)
    for b in batches.select_related("stock_item").order_by("-purchase__invoice_date", "-created_at"):
        by_item[str(b.stock_item_id)].append(b)
    out = []
    for sid, rows in by_item.items():
        left = have.get(sid, ZERO)
        for b in rows:  # newest first: what's on the shelf is the newest stock
            if left <= 0:
                break
            in_batch = min(left, b.qty)
            left -= in_batch
            if b.expiry_on <= today + timedelta(days=days):
                s = b.stock_item
                out.append({"stock_item": s.name, "unit": s.unit, "qty": _n(in_batch), "expiry_on": b.expiry_on,
                            "days_left": (b.expiry_on - today).days,
                            "value_paise": int(in_batch * s.cost_per_unit_paise) if s.cost_per_unit_paise else None})
    return sorted(out, key=lambda r: r["expiry_on"])


def stock_overview(location_ids=None) -> dict:
    rows = levels(location_ids)
    since = timezone.now() - timedelta(days=7)
    waste = _scope(Movement.objects.filter(kind="wastage", at__gte=since), location_ids) \
        .values("stock_item__name", "reason").annotate(q=Sum("qty"))
    waste_rows = []
    for w in waste:
        s = StockItem.objects.filter(name=w["stock_item__name"]).first()
        value = int(-w["q"] * s.cost_per_unit_paise) if s and s.cost_per_unit_paise is not None else None
        waste_rows.append({"item": w["stock_item__name"], "qty": _n(-w["q"]), "reason": w["reason"], "value_paise": value})
    rises = []
    month_ago = timezone.now() - timedelta(days=30)
    buys = Movement.objects.filter(kind="purchase", unit_cost_paise__isnull=False).order_by("-at")
    for s in StockItem.objects.filter(is_active=True):
        # The latest price against the last price paid before the past 30 days.
        new = buys.filter(stock_item=s).values_list("unit_cost_paise", flat=True).first()
        old = buys.filter(stock_item=s, at__lt=month_ago).values_list("unit_cost_paise", flat=True).first()
        if new and old and new > old * Decimal("1.03"):
            rises.append({"item": s.name, "unit": s.unit, "old_paise": round(float(old), 2),
                          "new_paise": round(float(new), 2), "change_pct": round(float((new - old) * 100 / old), 1)})
    pick = ("name", "unit", "on_hand", "days_left", "reorder_qty", "supplier_name")
    return {
        "out_of_stock": [{k: r[k] for k in pick} for r in rows if r["state"] == "out"],
        "running_low": [{k: r[k] for k in pick} for r in rows if r["state"] == "low"],
        "stock_value_paise": sum(r["value_paise"] for r in rows),
        "items_tracked": len(rows),
        "wastage_last_7_days": sorted(waste_rows, key=lambda w: -(w["value_paise"] or 0))[:8],
        "wastage_last_7_days_total_paise": sum(w["value_paise"] or 0 for w in waste_rows),
        "purchase_price_rises": rises,
        "suppliers_owed": [r for r in supplier_balances() if r["balance_paise"] > 0][:6],
        "expiring_soon": expiring(3, location_ids),
        "orders_to_place": [{"supplier": g["supplier_name"], "items": len(g["lines"]), "approx_cost_paise": g["total_paise"]}
                            for g in suggestions(location_ids)],
    }


def match_stock(name: str, items: dict):
    """The stock item a bill line names: exact, or without a "(kg)" unit note, or the one whose name it starts with."""
    import re as _re

    key = _re.sub(r"\s*\([^)]*\)\s*$", "", (name or "").strip()).lower()
    if not key:
        return None
    if key in items:
        return items[key]
    starts = [n for n in items if key.startswith(n) or n.startswith(key)]
    return items[max(starts, key=len)] if starts else None


INVOICE_TOOL = {
    "name": "record_invoice",
    "description": "Record what this supplier invoice or delivery bill says.",
    "input_schema": {"type": "object", "properties": {
        "supplier": {"type": "string"}, "invoice_number": {"type": "string"},
        "date": {"type": "string", "description": "YYYY-MM-DD"},
        "lines": {"type": "array", "items": {"type": "object", "properties": {
            "printed_name": {"type": "string", "description": "The item as printed"},
            "stock_item": {"type": "string", "description": "The matching name from the shop's list, or ''"},
            "qty": {"type": "number", "description": "Quantity in the matched item's unit"},
            "amount_rupees": {"type": "number", "description": "Line value before GST"},
            "gst_rupees": {"type": "number"}}, "required": ["printed_name", "qty", "amount_rupees"]}},
    }, "required": ["lines"]},
}


def read_invoice(image_bytes: bytes, media_type: str) -> dict:
    """Claude reads a supplier invoice photo into purchase lines for a person to check. Nothing is saved."""
    from django.conf import settings

    from ai import llm

    items = {s.name.lower(): s for s in StockItem.objects.filter(is_active=True)}
    catalogue = "\n".join(f"- {s.name} (unit: {s.get_unit_display()})" for s in items.values())
    message = llm.create(
        feature="ai.vision", model=settings.AI["FAST_MODEL"], max_tokens=1500, tools=[INVOICE_TOOL],
        system="You read Indian supplier invoices and delivery bills. Copy what is printed; never guess numbers. "
               "Match each line to the shop's stock list when it is clearly the same thing, and convert the quantity "
               "to that item's unit (for example 500 g is 0.5 for an item counted in kg).",
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.b64encode(image_bytes).decode()}},
            {"type": "text", "text": f"The shop's stock list:\n{catalogue}\n\nRead this invoice and call record_invoice."},
        ]}],
    )
    for block in message.content:
        if getattr(block, "type", "") != "tool_use":
            continue
        data = dict(block.input or {})
        name = (data.get("supplier") or "").strip()
        supplier = Supplier.objects.filter(Q(name__iexact=name) | Q(name__icontains=name[:12])).first() if name else None
        lines = []
        for ln in data.get("lines") or []:
            s = match_stock(ln.get("stock_item") or "", items)
            lines.append({"stock_item": str(s.id) if s else None, "stock_item_name": s.name if s else "",
                          "printed_name": ln.get("printed_name", ""), "qty": ln.get("qty") or 0,
                          "amount_paise": int(round(float(ln.get("amount_rupees") or 0) * 100)),
                          "gst_paise": int(round(float(ln.get("gst_rupees") or 0) * 100))})
        return {"supplier": str(supplier.id) if supplier else None, "supplier_name": name,
                "invoice_number": data.get("invoice_number", ""), "invoice_date": data.get("date") or None,
                "lines": lines}
    raise ValidationError({"detail": "Couldn't read that invoice. Try a clearer photo."})
