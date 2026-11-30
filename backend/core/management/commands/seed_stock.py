"""Demo stock for the demo businesses (dev only, fictional).

Stock items, suppliers and recipes for the café and the salons; stock used by every past bill; weekly purchases
that cover what was used (milk went up from ₹50 to ₹56 a litre three weeks ago); some wastage; last week's count.
It ends with milk, coffee powder and cups running low and paneer out, so the stock screen, the home feed and the
AI have something real to act on. Supplier phone numbers are left empty: add your own number to try WhatsApp orders.
"""

from datetime import datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from catalog.models import Item
from core.context import tenant_context
from inventory import services
from inventory.models import (
    CountLine,
    Movement,
    Purchase,
    PurchaseOrder,
    PurchaseOrderLine,
    RecipeLine,
    StockCount,
    StockItem,
    Supplier,
    SupplierEntry,
)
from sales.models import Order
from tenancy.models import Membership, Tenant

D = Decimal

# name, kind, unit, group, ₹ per unit, pack size, pack name, supplier key
CAFE_STOCK = [
    ("Milk", "ingredient", "l", "Dairy", 56, 1, "1 L packet", "milk"),
    ("Paneer", "ingredient", "kg", "Dairy", 360, 1, "1 kg block", "milk"),
    ("Butter", "ingredient", "kg", "Dairy", 520, D("0.5"), "500 g pack", "milk"),
    ("Coffee powder", "ingredient", "kg", "Dry goods", 640, D("0.5"), "500 g pack", "metro"),
    ("Tea leaves", "ingredient", "kg", "Dry goods", 420, D("0.25"), "250 g pack", "metro"),
    ("Sugar", "ingredient", "kg", "Dry goods", 46, 5, "5 kg bag", "metro"),
    ("Cocoa and flour mix", "ingredient", "kg", "Dry goods", 300, 1, "1 kg pack", "metro"),
    ("Gulab jamun mix", "ingredient", "kg", "Dry goods", 280, 1, "1 kg pack", "metro"),
    ("Dosa batter", "ingredient", "kg", "Fresh", 60, 5, "5 kg tub", "veg"),
    ("Potato", "ingredient", "kg", "Fresh", 30, 5, "5 kg bag", "veg"),
    ("Onion", "ingredient", "kg", "Fresh", 35, 5, "5 kg bag", "veg"),
    ("Bread", "ingredient", "pc", "Fresh", 3, 20, "loaf of 20 slices", "veg"),
    ("Puff pastry sheets", "ingredient", "pc", "Frozen", 8, 24, "box of 24", "metro"),
    ("Paper cups", "consumable", "pc", "Packaging", D("1.2"), 100, "sleeve of 100", "pack"),
    ("Takeaway boxes", "consumable", "pc", "Packaging", 4, 50, "bundle of 50", "pack"),
]
CAFE_SUPPLIERS = {"milk": ("Nandini Milk Parlour", 0, 1), "metro": ("Metro Cash & Carry", 7, 2),
                  "veg": ("Krishna Vegetables", 0, 1), "pack": ("PackRight Supplies", 15, 3)}
CAFE_RECIPES = {
    "Filter coffee": [("Milk", "0.1"), ("Coffee powder", "0.008"), ("Sugar", "0.01"), ("Paper cups", "0.3")],
    "Cappuccino": {"Regular": [("Milk", "0.18"), ("Coffee powder", "0.014"), ("Paper cups", "0.3")],
                   "Large": [("Milk", "0.26"), ("Coffee powder", "0.02"), ("Paper cups", "0.3")]},
    "Cold coffee": [("Milk", "0.25"), ("Coffee powder", "0.012"), ("Sugar", "0.02"), ("Paper cups", "0.5")],
    "Masala chai": [("Milk", "0.08"), ("Tea leaves", "0.006"), ("Sugar", "0.012"), ("Paper cups", "0.3")],
    "Masala dosa": [("Dosa batter", "0.18"), ("Potato", "0.12"), ("Onion", "0.04"), ("Butter", "0.01")],
    "Idli vada": [("Dosa batter", "0.2"), ("Onion", "0.02")],
    "Paneer sandwich": [("Bread", "2"), ("Paneer", "0.06"), ("Butter", "0.01"), ("Onion", "0.02"),
                        ("Takeaway boxes", "0.3")],
    "Veg puff": [("Puff pastry sheets", "1"), ("Potato", "0.05"), ("Onion", "0.02")],
    "Chocolate brownie": [("Cocoa and flour mix", "0.08"), ("Butter", "0.015"), ("Sugar", "0.02")],
    "Gulab jamun": [("Gulab jamun mix", "0.04"), ("Sugar", "0.03")],
}
CAFE_END = {"Milk": "0.3", "Coffee powder": "0.35", "Paper cups": "0.3", "Paneer": "0"}  # × suggested level

SALON_STOCK = [
    ("Salon shampoo", "consumable", "ml", "Hair care", D("0.9"), 1000, "1 L can", "pro"),
    ("Conditioner", "consumable", "ml", "Hair care", D("1.1"), 1000, "1 L can", "pro"),
    ("Hair colour", "consumable", "g", "Colour", D("6.5"), 60, "60 g tube", "pro"),
    ("Developer", "consumable", "ml", "Colour", D("0.6"), 1000, "1 L bottle", "pro"),
    ("Hair spa cream", "consumable", "ml", "Hair care", D("2.4"), 500, "500 ml tub", "pro"),
    ("Facial kit", "consumable", "pc", "Skin", 260, 1, "single kit", "mart"),
    ("Cleanser", "consumable", "ml", "Skin", D("1.5"), 500, "500 ml bottle", "mart"),
    ("Nail polish", "consumable", "ml", "Nails", 12, 15, "15 ml bottle", "nail"),
    ("Gel polish", "consumable", "ml", "Nails", 45, 10, "10 ml bottle", "nail"),
    ("Nail polish remover", "consumable", "ml", "Nails", D("0.5"), 500, "500 ml bottle", "nail"),
    ("Foot scrub", "consumable", "g", "Nails", D("1.2"), 500, "500 g tub", "nail"),
    ("Disposable gloves", "consumable", "pc", "Hygiene", 3, 100, "box of 100", "mart"),
    ("Shampoo 250 ml", "ready", "pc", "Retail", 390, 6, "carton of 6", "pro"),
    ("Hair serum", "ready", "pc", "Retail", 450, 6, "carton of 6", "pro"),
]
SALON_SUPPLIERS = {"pro": ("Lakme Pro Distributor", 15, 2), "mart": ("Beauty Mart Wholesale", 7, 2),
                   "nail": ("Glamour Nail Supplies", 0, 3)}
SALON_RECIPES = {
    "Haircut (women)": [("Salon shampoo", "15"), ("Conditioner", "10")],
    "Haircut (men)": [("Salon shampoo", "10")],
    "Blow-dry": [("Salon shampoo", "15"), ("Conditioner", "10")],
    "Hair colour": {"Root touch-up": [("Hair colour", "30"), ("Developer", "45"), ("Disposable gloves", "2")],
                    "Global": [("Hair colour", "60"), ("Developer", "90"), ("Disposable gloves", "2"),
                               ("Salon shampoo", "15")]},
    "Hair spa": [("Hair spa cream", "40"), ("Salon shampoo", "15")],
    "Clean-up": [("Cleanser", "10"), ("Disposable gloves", "2")],
    "Facial": [("Facial kit", "1"), ("Disposable gloves", "2")],
    "Manicure": [("Nail polish", "2"), ("Nail polish remover", "10")],
    "Pedicure": [("Nail polish", "2"), ("Nail polish remover", "10"), ("Foot scrub", "20")],
    "Gel polish": [("Gel polish", "3"), ("Nail polish remover", "5")],
    "Shampoo 250 ml": [("Shampoo 250 ml", "1")],
    "Hair serum": [("Hair serum", "1")],
}
SALON_END = {"Hair colour": "0.3", "Disposable gloves": "0.25", "Facial kit": "0"}

WASTE = {"Milk": ("1.5", "spoiled", "Left out overnight"), "Dosa batter": ("0.8", "spoiled", "Turned sour"),
         "Puff pastry sheets": ("4", "burnt", "Oven too hot"), "Hair colour": ("20", "spilled", "Mixed too much"),
         "Nail polish": ("5", "spilled", "Bottle dropped")}


def _packs(qty: Decimal, pack: Decimal, rounding=ROUND_CEILING) -> Decimal:
    return (qty / pack).to_integral_value(rounding) * pack if qty > 0 else D(0)


class Command(BaseCommand):
    help = "Create demo stock, suppliers, recipes, purchases, wastage and a count (dev only). Replaces earlier stock."

    def handle(self, *args, **opts):
        for tenant_id, name, template in Tenant.objects.using("platform").values_list("id", "name", "template"):
            with tenant_context(tenant_id):
                msg = self._seed(template)
            self.stdout.write(f"{name}: {msg}")

    def _reset(self):
        for model in (Movement, SupplierEntry, CountLine, StockCount, PurchaseOrderLine):
            model.objects.all().delete()
        for p in Purchase.objects.all():
            p.lines.all().delete()
        Purchase.objects.all().delete()
        PurchaseOrder.objects.all().delete()
        RecipeLine.objects.all().delete()
        StockItem.objects.all().delete()
        Supplier.objects.all().delete()

    def _seed(self, template: str) -> str:
        stock_rows, suppliers, recipes, end = ((CAFE_STOCK, CAFE_SUPPLIERS, CAFE_RECIPES, CAFE_END)
                                               if template == "cafe" else
                                               (SALON_STOCK, SALON_SUPPLIERS, SALON_RECIPES, SALON_END))
        self._reset()
        owner = Membership.objects.filter(role__key="owner").first()
        perms = frozenset({"inventory.stock.manage", "inventory.po.approve"})
        orders = Order.objects.filter(status="paid").order_by("paid_at")
        first = orders.first()
        if first is None:
            return "no bills, skipped"
        location = first.location
        tz = timezone.get_current_timezone()
        today = timezone.localdate()

        sup = {k: Supplier.objects.create(name=n, credit_days=c, lead_days=lead) for k, (n, c, lead) in suppliers.items()}
        items = {}
        for name, kind, unit, group, _rupees, pack, pack_name, skey in stock_rows:
            sold = Item.objects.filter(name=name).first() if kind == "ready" else None
            items[name] = StockItem.objects.create(name=name, kind=kind, unit=unit, group=group, pack_size=D(pack),
                                                   pack_name=pack_name, supplier=sup[skey], sold_item=sold)
        price = {r[0]: D(str(r[4])) * 100 for r in stock_rows}
        for item in Item.objects.filter(name__in=list(recipes)).prefetch_related("variants"):
            spec = recipes[item.name]
            if isinstance(spec, dict):
                for variant in item.variants.all():
                    for stock_name, qty in spec.get(variant.name, []):
                        RecipeLine.objects.create(item=item, variant=variant, stock_item=items[stock_name], qty=D(qty))
            else:
                for stock_name, qty in spec:
                    RecipeLine.objects.create(item=item, stock_item=items[stock_name], qty=D(qty))

        # Every past bill takes its recipe out of stock, at the time it was paid.
        for order in orders.filter(location=location).prefetch_related("lines"):
            services.consume_order(order)

        def at(day, hour=8):
            return timezone.make_aware(datetime.combine(day, time(hour, 0)), tz)

        def used(stock_item, start, end_):
            q = Movement.objects.filter(stock_item=stock_item, kind__in=["sale", "sale_reversal"],
                                        at__gte=at(start, 0), at__lt=at(end_, 0)).values_list("qty", flat=True)
            return -sum(q, D(0))

        def have_at(stock_item, moment=None):
            qs = Movement.objects.filter(stock_item=stock_item)
            if moment is not None:
                qs = qs.filter(at__lt=moment)
            return sum(qs.values_list("qty", flat=True), D(0))

        def buy(supplier, day, lines, invoice):
            p = services.save_purchase({"location": location, "supplier": supplier, "invoice_date": day,
                                        "invoice_number": invoice}, lines, owner)
            services.post_purchase(p, owner, perms)
            Movement.objects.filter(purchase=p).update(at=at(day, 7))
            Purchase.objects.filter(id=p.id).update(posted_at=at(day, 7))
            return p

        # Weekly purchases: what the coming week needs, less what is on the shelf, in whole packs.
        # Milk cost ₹50 a litre until three weeks ago.
        start = timezone.localtime(first.paid_at).date()
        rise_on = today - timedelta(days=21)
        week, n = start, 0
        while week + timedelta(days=7) <= today - timedelta(days=3):
            for key, supplier in sup.items():
                lines = []
                for s in (i for i in items.values() if i.supplier_id == supplier.id):
                    qty = _packs(used(s, week, week + timedelta(days=7)) - have_at(s, at(week, 7)), s.pack_size)
                    if qty <= 0:
                        continue
                    unit = price[s.name] if not (s.name == "Milk" and week < rise_on) else D(5000)
                    lines.append({"stock_item": s, "qty": qty, "amount_paise": int(qty * unit),
                                  "gst_paise": 0 if s.group in ("Dairy", "Fresh") else int(qty * unit * D("0.05"))})
                if lines:
                    n += 1
                    buy(supplier, week, lines, f"{key.upper()}-{3100 + n}")
            week += timedelta(days=7)

        # Wastage this week, then last week's full count with two small differences.
        for name, (qty, reason, note) in WASTE.items():
            if name in items:
                services.record_wastage(location, items[name], D(qty), reason, note, owner)
                Movement.objects.filter(kind="wastage", stock_item=items[name]).update(at=at(today - timedelta(days=2), 21))
        count_day = today - timedelta(days=8)
        count = StockCount.objects.create(location=location, status=StockCount.Status.DONE, full=True,
                                          started_by=owner, finished_by=owner, finished_at=at(count_day, 22),
                                          note="Weekly count")
        for i, s in enumerate(items.values()):
            book = sum(Movement.objects.filter(stock_item=s, at__lt=at(count_day, 22)).values_list("qty", flat=True),
                       D(0))
            diff = {0: D("-0.8"), 3: D("-0.3")}.get(i, D(0)) if template == "cafe" else (
                {0: D("-40")}.get(i, D(0)))
            counted = max(D(0), book + diff)
            CountLine.objects.create(count=count, stock_item=s, book=book, counted=counted,
                                     reason="Spillage" if counted != book else "")
            if counted != book:
                Movement.objects.create(location=location, stock_item=s, kind=Movement.Kind.COUNT, qty=counted - book,
                                        unit_cost_paise=s.cost_per_unit_paise, count=count, note="Spillage",
                                        created_by=owner, at=at(count_day, 22))

        # The last delivery, three days ago, sets where stock ends today: enough of most things, a few running
        # low (bought a little short), paneer or facial kits not bought at all.
        per_day = services.usage_per_day([str(location.id)])
        last = today - timedelta(days=3)
        targets = {}
        for key, supplier in sup.items():
            lines = []
            for s in (i for i in items.values() if i.supplier_id == supplier.id):
                have = have_at(s)
                keep = per_day.get(str(s.id), D(0)) * (supplier.lead_days + 3)
                targets[s.id] = keep * D(end.get(s.name, "1.3"))
                short = s.name in end
                qty = _packs(targets[s.id] - have, s.pack_size, ROUND_FLOOR if short else ROUND_CEILING)
                if qty > 0:
                    lines.append({"stock_item": s, "qty": qty, "amount_paise": int(qty * price[s.name]),
                                  "gst_paise": 0})
            if lines:
                n += 1
                p = buy(supplier, last, lines, f"{key.upper()}-{3100 + n}")
                if key in ("metro", "mart"):  # this one came against an order
                    po = PurchaseOrder.objects.create(number=1000 + n, supplier=supplier, location=location,
                                                      status=PurchaseOrder.Status.RECEIVED, created_by=owner,
                                                      expected_on=last, sent_at=at(last - timedelta(days=2), 18))
                    for ln in p.lines.all():
                        PurchaseOrderLine.objects.create(order=po, stock_item=ln.stock_item, qty=ln.qty,
                                                         expected_cost_paise=ln.amount_paise)
                    Purchase.objects.filter(id=p.id).update(order=po)
        for s in items.values():  # last night's spot check of the short items
            have = have_at(s)
            target = D(0) if end.get(s.name) == "0" else targets.get(s.id, have).quantize(D("1") if s.unit in ("pc", "g", "ml") else D("0.1"))
            if s.name in end and have != target:
                Movement.objects.create(location=location, stock_item=s, kind=Movement.Kind.COUNT, qty=target - have,
                                        unit_cost_paise=s.cost_per_unit_paise,
                                        note="None left at closing" if target == 0 else "Spot check at closing",
                                        created_by=owner, at=at(today - timedelta(days=1), 22))

        # Pay suppliers: everything older than their credit days, except Metro's / Beauty Mart's last bill.
        for key, supplier in sup.items():
            for e in supplier.entries.filter(kind="invoice").order_by("on"):
                late_one = key in ("metro", "mart") and e.on >= today - timedelta(days=14)
                if not late_one and e.on + timedelta(days=supplier.credit_days) <= today:
                    SupplierEntry.objects.create(supplier=supplier, kind="payment", amount_paise=-e.amount_paise,
                                                 on=e.on + timedelta(days=supplier.credit_days), method="upi",
                                                 reference=f"UPI{e.reference}", created_by=owner)
        moves = Movement.objects.count()
        return f"{len(items)} stock items, {len(sup)} suppliers, {n} purchases, {moves} stock movements"
