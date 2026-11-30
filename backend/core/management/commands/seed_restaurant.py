"""Grow Morning Mist Café into a full café-restaurant for the demo (dev only; every person and number is made up).

- A real menu: about 40 dishes in 8 sections, with recipes on stock items, add-ons and sizes, priced so menu
  engineering shows stars, plowhorses, puzzles and dogs. The starter items stay; QA leftovers are switched off.
- Every table has history: about 60% of past bills become dine-in bills at a table (the terrace busier in the
  evening), the rest takeaway or counter, with guest counts, waiters and time at the table.
- About 30% more trade over the last 3 weeks using the new dishes: table bills with waiters, regulars earning and
  using loyalty points, the stock bought for them (in Expenses) and a little wastage.
- Sales targets (daily, weekly, monthly) and a credits budget; held bills have their kitchen tickets.

Safe to run again: it only adds what is missing. Nothing is ever sent (WhatsApp, SMS and email are off in this
process). `--dry-run` does everything, prints the result and rolls it all back.

    python manage.py seed_restaurant [--business "Morning Mist Café"] [--days 21] [--dry-run]
"""

import random
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Sum
from django.utils import timezone

from core.context import tenant_context
from core.management import demo_kit as kit


class _DryRun(Exception):
    pass


class Command(BaseCommand):
    help = "Seed a full café-restaurant demo: menu, recipes, table history, extra trade and targets (dev only)."

    def add_arguments(self, parser):
        parser.add_argument("--business", default=kit.DEMO_BUSINESS, help="Business name or id")
        parser.add_argument("--days", type=int, default=21, help="Days of extra trade to add")
        parser.add_argument("--dry-run", action="store_true", help="Show what would happen, then roll it back")

    def handle(self, *args, business=None, days=21, dry_run=False, **opts):
        self.verbosity = opts.get("verbosity", 1)
        with kit.no_messages():
            try:
                tenant = kit.find_business(business)
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
            self.say(f"{tenant.name}: seeding the restaurant demo{' (dry run)' if dry_run else ''}")
            try:
                with tenant_context(tenant.id), kit.no_ad_views():
                    cast = kit.Cast()
                    with kit.as_member(cast.owner):
                        self.rnd = random.Random(f"restaurant-{tenant.id}")
                        self._seed(cast, days)
                    if dry_run:
                        raise _DryRun
            except _DryRun:
                self.say("dry run: everything above was rolled back")
                return
        self.say("done")

    def say(self, text: str) -> None:
        self.stdout.write(text)
        self.stdout.flush()

    # ------------------------------------------------------------------------------------------------------------------
    def _seed(self, cast, days: int) -> None:
        self.say("  menu: " + self._menu(cast))
        self.say("  tables: " + self._link_history(cast))
        self.say("  extra trade: " + self._extra_trade(cast, days))
        self.say("  wastage: " + self._wastage(cast))
        self.say("  feedback: " + self._feedback(cast))
        self.say("  targets: " + self._targets(cast))
        self.say("  credits budget: " + self._budget())
        tidied = kit.tidy_floor(cast, log=self.say)
        sent = kit.send_missing_tickets(cast, log=self.say)
        self.say(f"  floor: {tidied} stale bills/tables tidied, {sent} kitchen tickets sent for held bills")
        self.say("  menu engineering (30 days): " + self._classes(self.verbosity))

    # ---- the menu ----------------------------------------------------------------------------------------------------
    def _menu(self, cast) -> str:
        from catalog.models import Category, Item, ItemModifierGroup, ItemVariant, Modifier, ModifierGroup
        from inventory.models import RecipeLine, StockItem, Supplier
        from inventory.services import sync_item_costs
        from resources.models import Resource

        cats = {}
        for name, position, colour in kit.CATEGORIES:
            cat = Category.objects.filter(name=name).first()
            if cat is None:
                cat = Category.objects.create(name=name, position=position, color=colour, tax_inclusive=True)
            elif cat.position != position or not cat.is_active:
                cat.position, cat.is_active = position, True
                cat.save(update_fields=["position", "is_active", "updated_at"])
            cats[name] = cat
        for item_name, (old, new) in kit.MOVES.items():
            Item.objects.filter(name=item_name, category__name=old).update(category=cats[new], updated_at=timezone.now())
        Category.objects.filter(name="Food", is_active=True).exclude(items__is_active=True).update(
            is_active=False, updated_at=timezone.now())  # its dishes moved to the new sections
        # QA leftovers: switched off, never deleted.
        Item.objects.filter(name__in=["QA test item", "QA Test Combo"], is_active=True).update(
            is_active=False, updated_at=timezone.now())
        Resource.objects.filter(name="Rooftop test", is_active=True).update(is_active=False, updated_at=timezone.now())

        suppliers = {s.name: s for s in Supplier.objects.all()}
        for name in {spec[3] for spec in kit.STOCK.values()} | {"PackRight Supplies"}:
            if name not in suppliers:
                suppliers[name] = Supplier.objects.create(
                    name=name, lead_days=1, credit_days=7 if name == kit.POULTRY else 15,
                    delivery_days=list(range(7)) if name in (kit.POULTRY, kit.KRISHNA) else [0, 3])
        stock = {s.name: s for s in StockItem.objects.all()}
        made_stock = 0
        for name, (unit, group, cost, supplier, pack, pack_name, life, _gst) in {**EXISTING_STOCK, **kit.STOCK}.items():
            if name in stock:
                continue
            kind = "consumable" if group == "Packaging" else "ingredient"
            stock[name] = StockItem.objects.create(
                name=name, kind=kind, unit=unit, group=group, cost_per_unit_paise=Decimal(cost),
                supplier=suppliers.get(supplier), pack_size=Decimal(str(pack)), pack_name=pack_name,
                shelf_life_days=life)
            made_stock += 1

        made_items, recipe_lines, touched = 0, 0, []
        for position, (cat, name, price, recipe, _w, _meals, _role, variants) in enumerate(kit.NEW_ITEMS):
            item = Item.objects.filter(name=name).first()
            if item is None:
                item = Item.objects.create(category=cats[cat], name=name, price_paise=price * 100, tax_bp=500,
                                           hsn_code="996331", position=position + 20)
                for v_pos, (v_name, v_price, _) in enumerate(variants):
                    ItemVariant.objects.create(item=item, name=v_name, price_paise=v_price * 100, position=v_pos)
                made_items += 1
            if RecipeLine.objects.filter(item=item).exists():
                continue
            touched.append(item.id)
            for stock_name, qty in recipe.items():
                RecipeLine.objects.create(item=item, stock_item=stock[stock_name], qty=Decimal(str(qty)))
                recipe_lines += 1
            for v_name, _, v_recipe in variants:
                variant = item.variants.filter(name=v_name).first()
                for stock_name, qty in (v_recipe or {}).items():
                    if variant:
                        RecipeLine.objects.create(item=item, variant=variant, stock_item=stock[stock_name],
                                                  qty=Decimal(str(qty)))
                        recipe_lines += 1
        if touched:
            sync_item_costs(touched, cast.owner)  # each dish costs what its recipe costs (recorded as a cost change)

        for g_pos, (g_name, low, high, options, items) in enumerate(kit.MODIFIER_GROUPS):
            group = ModifierGroup.objects.filter(name=g_name).first() or ModifierGroup.objects.create(
                name=g_name, min_select=low, max_select=high, position=10 + g_pos)
            for m_pos, (m_name, price, cost) in enumerate(options):
                if not group.modifiers.filter(name=m_name).exists():
                    Modifier.objects.create(group=group, name=m_name, price_delta_paise=price * 100, cost_paise=cost,
                                            position=m_pos)
            for item in Item.objects.filter(name__in=items):
                ItemModifierGroup.objects.get_or_create(item=item, group=group)
        for g_name, items in kit.EXTRA_LINKS.items():
            group = ModifierGroup.objects.filter(name=g_name, is_active=True).first()
            for item in Item.objects.filter(name__in=items) if group else []:
                ItemModifierGroup.objects.get_or_create(item=item, group=group, defaults={"position": 1})
        for m_name, cost in kit.MODIFIER_COSTS.items():
            Modifier.objects.filter(name=m_name, cost_paise__isnull=True).update(cost_paise=cost)

        active = Item.objects.filter(is_active=True)
        return (f"{made_items} new dishes, {made_stock} new stock items, {recipe_lines} recipe lines; "
                f"{active.count()} dishes on sale in {Category.objects.filter(is_active=True).count()} sections")

    # ---- every table has history -------------------------------------------------------------------------------------
    def _link_history(self, cast) -> str:
        from sales.models import Order
        from tenancy.models import Membership

        tables = kit.dining_tables(cast.location)
        if not tables:
            return "no tables here, skipped"
        today_start, _ = kit.day_bounds(timezone.localdate())
        people = kit.human_order_ids()
        owners = set(Membership.objects.filter(role__key="owner").values_list("id", flat=True))
        todo = [o for o in Order.objects.filter(location=cast.location, status="paid", mode="counter",
                                                resource__isnull=True, paid_at__lt=today_start)
                .annotate(n=Count("lines")).order_by("paid_at") if str(o.id) not in people]
        by_day = defaultdict(list)
        for o in todo:
            by_day[timezone.localtime(o.paid_at).date()].append(o)
        modes = defaultdict(int)
        for day, orders in by_day.items():
            occupancy = self._occupancy(cast, day)
            for o in orders:
                r = random.Random(f"link-{o.id}")
                hour = timezone.localtime(o.paid_at).hour
                covers = o.covers or max(1, min(4, o.n // 2 + 1))
                p_dine = 0.5 + 0.12 * (covers >= 2) + 0.08 * (o.n >= 3) - (0.3 if hour < 10 and o.n == 1 else 0)
                roll = r.random()
                waiter = cast.waiter(r)
                fields = {}
                if roll < p_dine:
                    dwell = kit.dwell_minutes(r, covers, hour)
                    start = o.paid_at - timedelta(minutes=dwell)
                    table = occupancy.choose(r, tables, start, o.paid_at, hour, covers)
                    if table is not None:
                        occupancy.add(table.id, start, o.paid_at)
                        fields = {"mode": "dine_in", "resource": table, "covers": covers, "created_at": start,
                                  "token": None}
                if not fields:
                    takeaway = roll < p_dine or roll < p_dine + (1 - p_dine) * 0.6
                    fields = {"mode": "takeaway" if takeaway else "counter", "covers": 1 if takeaway else min(covers, 2)}
                    waiter = cast.cashier
                if o.created_by_id is None or o.created_by_id in owners:
                    fields["created_by"] = waiter  # seeded history was all billed by the owner; spread it to the team
                elif fields["mode"] == "counter" and o.covers == fields["covers"]:
                    continue  # sorted on an earlier run: stays at the counter
                Order.objects.filter(id=o.id).update(**fields)
                modes[fields["mode"]] += 1
        dine = Order.objects.filter(location=cast.location, status="paid", resource__isnull=False)
        per_table = dict(dine.values_list("resource__name").annotate(n=Count("id")))
        empty = [t.name for t in tables if not per_table.get(t.name)]
        share = round(modes["dine_in"] * 100 / max(1, sum(modes.values())))
        if not modes:
            return f"already sorted; {dine.count()} table bills in all"
        return (f"{sum(modes.values())} past bills sorted ({share}% at a table, {modes['takeaway']} takeaway, "
                f"{modes['counter']} counter); {dine.count()} table bills in all"
                + (f"; no bills yet at {', '.join(empty)}" if empty else ""))

    @staticmethod
    def _occupancy(cast, day) -> kit.Occupancy:
        from sales.models import Order

        start, end = kit.day_bounds(day)
        occupancy = kit.Occupancy()
        for rid, opened, paid in Order.objects.filter(location=cast.location, resource__isnull=False,
                                                      paid_at__gte=start, paid_at__lt=end).values_list(
                "resource_id", "created_at", "paid_at"):
            occupancy.add(rid, min(opened, paid - timedelta(minutes=20)), paid)
        return occupancy

    # ---- three more weeks of trade with the new dishes -----------------------------------------------------------------
    def _extra_trade(self, cast, days: int) -> str:
        from catalog.models import Item
        from sales import services as sales
        from sales.models import Order

        today = timezone.localdate()
        new_ids = set(Item.objects.filter(name__in=kit.new_item_names()).values_list("id", flat=True))
        menu = kit.Menu()
        tables = kit.dining_tables(cast.location)
        plan = []
        for back in range(days, 0, -1):
            day = today - timedelta(days=back)
            start, end = kit.day_bounds(day)
            paid = Order.objects.filter(location=cast.location, status="paid", paid_at__gte=start, paid_at__lt=end)
            if paid.filter(lines__item_id__in=new_ids).exists():
                continue  # this day was done on an earlier run
            base = paid.aggregate(s=Sum("total_paise"))["s"] or 0
            if not base:
                continue
            r = random.Random(f"extras-{cast.location.id}-{day}")
            goal, planned = base * r.uniform(0.27, 0.33), 0
            while planned < goal:
                bill = self._plan_bill(r, menu, day, bool(tables))
                bill["total"] = sales.price_cart(cast.location, bill["lines"], perms=cast.perms).totals.total_paise
                planned += bill["total"]
                plan.append(bill)
        if not plan:
            return "already there"
        bought = self._buy_stock(cast, plan, days)
        regulars, fresh = kit.demo_customers(self.rnd, count=6)
        made, dine, guests = 0, 0, set()
        occupancy_by_day = {}
        for bill in sorted(plan, key=lambda b: b["when"]):
            r = bill["rnd"]
            day = timezone.localtime(bill["when"]).date()
            occupancy = occupancy_by_day.get(day) or occupancy_by_day.setdefault(day, self._occupancy(cast, day))
            table = None
            if bill["dine"]:
                table = occupancy.choose(r, tables, bill["opened"], bill["when"], bill["hour"], bill["covers"])
                if table is not None:
                    occupancy.add(table.id, bill["opened"], bill["when"])
            customer = None
            if r.random() < 0.45 and (regulars or fresh):
                customer = r.choice(fresh) if fresh and r.random() < 0.15 else r.choice(regulars or fresh)
            redeem = self._redeem(customer, r)
            member = cast.waiter(r) if table is not None else cast.cashier
            try:
                kit.ring_up(cast, member=member, lines=bill["lines"], covers=bill["covers"] if table else 1,
                            mode="dine_in" if table else "takeaway", customer=customer, method=kit.pay_method(r),
                            redeem=redeem, table=table, when=bill["when"],
                            opened=bill["opened"] if table else bill["when"] - timedelta(minutes=3), rnd=r)
            except Exception as exc:  # noqa: BLE001 - e.g. a dish switched off since: skip that one bill
                self.say(f"    skipped a bill on {day}: {exc}")
                continue
            made += 1
            dine += table is not None
            if customer:
                guests.add(customer.id)
        for c in fresh:  # new faces who, as it turned out, never came: not kept as empty guest records
            if not c.orders.exists() and not c.loyalty_entries.exists():
                c.delete()
        return (f"{made} bills over {days} days ({dine} at tables, {made - dine} takeaway), {len(guests)} loyalty "
                f"customers; stock bought: {bought}")

    def _plan_bill(self, r, menu, day, has_tables: bool) -> dict:
        dine = has_tables and r.random() < 0.72
        hours = DINE_HOURS if dine else TAKEAWAY_HOURS
        hour = r.choices(list(hours), weights=list(hours.values()))[0]
        covers = r.choices([1, 2, 3, 4, 5], weights=[20, 45, 20, 12, 3])[0] if dine else 1
        when = kit.local(day, hour, r.randint(0, 59))
        opened = when - timedelta(minutes=kit.dwell_minutes(r, covers, hour))
        lines = menu.party(r, covers, hour, takeaway=not dine)
        return {"rnd": random.Random(r.random()), "dine": dine, "hour": hour, "covers": covers, "when": when,
                "opened": opened, "lines": lines}

    @staticmethod
    def _redeem(customer, r) -> int:
        from loyalty.services import balance, program

        if customer is None or r.random() > 0.12:
            return 0
        p = program()
        if not p.is_active or balance(customer) < p.min_redeem_points + 50:
            return 0
        return p.min_redeem_points

    def _buy_stock(self, cast, plan, days: int) -> str:
        """What the new dishes use, bought in three weekly deliveries before it was needed (shown in Expenses)."""
        from inventory import services as stock
        from inventory.models import Movement, Purchase, StockItem, Supplier, SupplierEntry
        from money.models import Expense

        needs: dict[str, Decimal] = defaultdict(Decimal)
        recipes = stock._recipes({line["item"] for bill in plan for line in bill["lines"]})
        for bill in plan:
            for line in bill["lines"]:
                for rl in stock._lines_for(recipes, line["item"], line.get("variant")):
                    needs[str(rl.stock_item_id)] += rl.qty * Decimal(str(line["qty"]))
        have = stock.on_hand([cast.location.id])
        items = {str(s.id): s for s in StockItem.objects.filter(id__in=list(needs)).select_related("supplier")}
        gst = {name: spec[7] for name, spec in {**EXISTING_STOCK, **kit.STOCK}.items()}
        today = timezone.localdate()
        dates = [today - timedelta(days=days + 1), today - timedelta(days=max(1, days * 2 // 3)),
                 today - timedelta(days=max(1, days // 3))]
        orders: dict = defaultdict(list)  # (date, supplier) -> lines
        for sid, need in needs.items():
            s = items[sid]
            left = have.get(sid, Decimal(0)) - need
            buy = need * 5 / days - left  # finish with about five days in hand
            if buy <= 0 or s.cost_per_unit_paise is None:
                continue
            pack = s.pack_size if s.pack_size and s.pack_size > 0 else Decimal(1)
            for d in dates:
                qty = (buy / len(dates) / pack).to_integral_value(ROUND_CEILING) * pack
                amount = int(qty * s.cost_per_unit_paise)
                orders[(d, s.supplier_id)].append({"stock_item": s, "qty": qty, "amount_paise": amount,
                                                   "gst_paise": amount * gst.get(s.name, 5) // 100})
        posted, total = 0, 0
        perms = frozenset({"inventory.stock.manage"})
        for (d, supplier_id), lines in sorted(orders.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
            supplier = Supplier.objects.filter(id=supplier_id).first()
            number = f"{''.join(w[0] for w in (supplier.name if supplier else 'Cash').split())[:3].upper()}-{d:%y%m%d}"
            if Purchase.objects.filter(supplier=supplier, invoice_number=number).exists():
                continue
            purchase = stock.save_purchase({"location": cast.location, "supplier": supplier, "invoice_date": d,
                                      "invoice_number": number}, lines, cast.owner)
            stock.post_purchase(purchase, cast.owner, perms)
            at = kit.local(d, 10, 30)
            Purchase.objects.filter(id=purchase.id).update(created_at=at, posted_at=at, updated_at=at)
            Movement.objects.filter(purchase=purchase).update(at=at, created_at=at, updated_at=at)
            Expense.objects.filter(source="purchase", source_ref=str(purchase.id)).update(created_at=at, decided_at=at)
            if supplier and d < today - timedelta(days=supplier.credit_days or 7):  # paid on their terms
                entry = stock.pay_supplier(supplier, purchase.total_paise, "upi", number, "Paid on credit terms", cast.owner)
                paid_on = d + timedelta(days=supplier.credit_days or 7)
                SupplierEntry.objects.filter(id=entry.id).update(on=paid_on, created_at=kit.local(paid_on, 18))
            posted += 1
            total += purchase.total_paise
        return f"{posted} purchases ({kit.money(total)})" if posted else "none needed"

    # ---- a little wastage, a few words from guests ---------------------------------------------------------------------
    def _wastage(self, cast) -> str:
        from inventory.models import Movement, StockItem
        from inventory.services import record_wastage

        today = timezone.localdate()
        made = 0
        for back, name, qty, reason, note in WASTAGE:
            s = StockItem.objects.filter(name=name).first()
            if s is None or Movement.objects.filter(kind="wastage", stock_item=s, note=note).exists():
                continue
            at = kit.local(today - timedelta(days=back), 22, 15)
            m = record_wastage(cast.location, s, qty, reason, note, cast.cook)
            Movement.objects.filter(id=m.id).update(at=at, created_at=at, updated_at=at)
            made += 1
        return f"{made} entries" if made else "already there"

    def _feedback(self, cast) -> str:
        from catalog.models import Item
        from feedback.models import Feedback
        from sales.models import Order

        if Feedback.objects.filter(comment__in=[c for _, c, _ in FEEDBACK]).exists():
            return "already there"
        new_ids = list(Item.objects.filter(name__in=kit.new_item_names()).values_list("id", flat=True))
        since = timezone.now() - timedelta(days=14)
        orders = list(Order.objects.filter(location=cast.location, status="paid", customer__isnull=False,
                                           feedback__isnull=True, resource__isnull=False, paid_at__gte=since,
                                           lines__item_id__in=new_ids).distinct().order_by("paid_at"))
        made = 0
        for order, (rating, comment, reply) in zip(orders[:: max(1, len(orders) // len(FEEDBACK))], FEEDBACK,
                                                   strict=False):
            f = Feedback.objects.create(order=order, customer_id=order.customer_id, location=cast.location,
                                        rating=rating, comment=comment, went_to_google=rating == 5,
                                        status="resolved" if reply else "seen", reply=reply)
            Feedback.objects.filter(id=f.id).update(created_at=order.paid_at + timedelta(hours=1, minutes=20))
            made += 1
        return f"{made} ratings on the new dishes"

    # ---- targets and the credits budget --------------------------------------------------------------------------------
    def _targets(self, cast) -> str:
        from audit.services import record
        from home.models import Target
        from sales.reports import sales_by_day

        today = timezone.localdate()
        recent = sales_by_day(today - timedelta(days=14), today - timedelta(days=1))
        day = recent["average_day_paise"]
        if not day:
            return "no recent sales to set them from"

        def round_to(paise, step_rupees):
            step = step_rupees * 100
            return int(-(-paise // step) * step)

        daily = round_to(day * 1.08, 500)  # a little above an average day: reachable, not automatic
        wanted = [("daily_sales", None, daily), ("daily_sales", cast.location, daily),
                  ("weekly_sales", None, round_to(daily * 7, 1000)), ("monthly_sales", None, round_to(daily * 30, 5000))]
        made = []
        for kind, location, amount in wanted:
            _, created = Target.objects.get_or_create(kind=kind, location=location, defaults={"amount_paise": amount})
            if created:
                made.append(f"{kind.split('_')[0]}{' ' + location.name if location else ''} {kit.money(amount)}")
                record("home.target_set", summary=f"{kind.replace('_', ' ').capitalize()} target set to "
                                                  f"{kit.money(amount)}",
                       after={"location": str(location.id) if location else None, "amount_paise": amount})
        return ", ".join(made) or "already set"

    @staticmethod
    def _budget() -> str:
        from metering.models import Budget

        made = 0
        for feature, rupees in BUDGETS:
            _, created = Budget.objects.get_or_create(feature=feature, defaults={
                "monthly_limit_inr_paise": rupees * 100, "warn_at_percent": 80, "hard_stop": False})
            made += created
        return f"{made} monthly limits" if made else "already set"

    def _classes(self, verbosity: int = 1) -> str:
        from sales.reports import item_performance

        counts = defaultdict(list)
        for row in item_performance(30)["items"]:
            counts[row.get("class", "?")].append(row["name"])
            if verbosity >= 2:
                self.say(f"    {row.get('class', '?'):9} {row['qty']:6.0f}  {kit.money(row['margin_per_unit_paise'])}/unit"
                         f"  {row['name']}")
        return "; ".join(f"{k} {len(v)} ({', '.join(v[:3])}{'…' if len(v) > 3 else ''})"
                         for k, v in sorted(counts.items()))


# Hours of the extra trade: table guests come for breakfast, lunch and dinner; takeaway is morning coffee and evening.
DINE_HOURS = {8: 5, 9: 7, 10: 5, 11: 3, 12: 6, 13: 9, 14: 6, 15: 3, 16: 4, 17: 6, 18: 7, 19: 7, 20: 5, 21: 2}
TAKEAWAY_HOURS = {8: 8, 9: 9, 10: 5, 11: 3, 12: 4, 13: 5, 14: 3, 15: 3, 16: 5, 17: 6, 18: 5, 19: 3, 20: 2}

# Stock the recipes also use, if a business doesn't have it yet (Morning Mist does; the test shop doesn't).
EXISTING_STOCK = {
    "Milk": ("l", "Dairy", 5600, kit.NANDINI, 1, "1 L packet", 2, 0),
    "Butter": ("kg", "Dairy", 52000, kit.NANDINI, 0.5, "500 g pack", 30, 12),
    "Paneer": ("kg", "Dairy", 36000, kit.NANDINI, 1, "1 kg block", 5, 5),
    "Coffee powder": ("kg", "Dry goods", 64000, kit.METRO, 0.5, "500 g pack", None, 5),
    "Tea leaves": ("kg", "Dry goods", 42000, kit.METRO, 0.25, "250 g pack", None, 5),
    "Sugar": ("kg", "Dry goods", 4600, kit.METRO, 5, "5 kg bag", None, 5),
    "Cocoa and flour mix": ("kg", "Dry goods", 30000, kit.METRO, 1, "1 kg pack", None, 18),
    "Bread": ("pc", "Fresh", 300, kit.KRISHNA, 20, "loaf of 20 slices", 3, 0),
    "Dosa batter": ("kg", "Fresh", 6000, kit.KRISHNA, 5, "5 kg tub", 3, 0),
    "Onion": ("kg", "Fresh", 3500, kit.KRISHNA, 5, "5 kg bag", 14, 0),
    "Potato": ("kg", "Fresh", 3000, kit.KRISHNA, 5, "5 kg bag", 14, 0),
    "Paper cups": ("pc", "Packaging", 120, "PackRight Supplies", 100, "sleeve of 100", None, 18),
    "Takeaway boxes": ("pc", "Packaging", 400, "PackRight Supplies", 50, "bundle of 50", None, 18),
}

WASTAGE = [
    (12, "Chicken", "0.4", "expired", "Past its use-by, binned at closing"),
    (9, "Croissants (frozen)", "3", "other", "Thawed too many for a slow Monday"),
    (6, "Curd", "0.5", "spoiled", "Turned sour overnight"),
    (4, "Avocado", "2", "spoiled", "Overripe, brown inside"),
    (2, "Milk", "2", "spilled", "Jug knocked over during the rush"),
]

FEEDBACK = [
    (5, "The chicken biryani bowl is generous and properly spiced. Will order again.", ""),
    (5, "Mysore masala dosa was crisp and the chutney fresh. Lovely terrace in the evening.", ""),
    (4, "Café latte was great. The veg club sandwich could use a little more filling.", ""),
    (2, "Waited 30 minutes for our burgers on Saturday night.", "Called to apologise; dessert on us next time."),
    (5, "Aloo paratha with curd like home. Staff were very warm.", ""),
    (3, "Tiramisu was nice but a bit small for the price.", "Thanked them; reviewing the jar size."),
]

BUDGETS = [("ai.chat", 1500), ("voice.tts", 400), ("image.generate", 800), ("whatsapp.marketing", 1000)]
