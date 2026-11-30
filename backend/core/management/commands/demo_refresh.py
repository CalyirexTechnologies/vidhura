"""Bring the demo businesses up to the moment (dev only): run it on the morning of a demo.

Adds fictional bills for any days since the last one, and today's bills so far (in proportion to how much of the
business day has passed), then refreshes today's rota and clock-ins. Stock, loyalty points and tokens follow the
new bills on their own, exactly as at a real counter.
"""

import random
from datetime import datetime, time, timedelta

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone

from access.policy import effective_permissions
from catalog.models import Item
from core.context import tenant_context
from customers.models import Customer
from sales.models import Order
from tenancy.models import Location, Membership, Tenant
from tenancy.services import enabled_modules


class Command(BaseCommand):
    help = "Top up the demo businesses with bills up to now and refresh today's attendance (dev only)."

    def handle(self, *args, **opts):
        from core.management.commands.seed_sales import PROFILE
        from core.management.commands.seed_sales import Command as SeedSales

        seed = SeedSales()
        for tenant_id, name, template in Tenant.objects.using("platform").values_list("id", "name", "template"):
            if template not in PROFILE:
                continue
            with tenant_context(tenant_id):
                n = self._top_up(seed, PROFILE[template], tenant_id)
                seated = self._seat_tables(tenant_id) if template == "cafe" else ""
            self.stdout.write(f"{name}: {n} new bills{seated}")
        call_command("seed_team", stdout=self.stdout)

    def _seat_tables(self, tenant_id) -> str:
        """A lunchtime floor: a few parties seated with bills running, one table waiting to be cleaned."""
        from resources.models import Resource
        from resources.services import seat
        from sales.services import checkout

        owner = Membership.objects.select_related("role").filter(role__key="owner").order_by("created_at").first()
        location = Location.objects.order_by("created_at").first()
        if owner is None or location is None:
            return ""
        waiter = (Membership.objects.filter(title__icontains="server", status="active").first()
                  or Membership.objects.filter(role__key="cashier", status="active").first() or owner)
        open_tables = set(Order.objects.filter(status="open", resource__isnull=False).values_list("resource_id", flat=True))
        plan = [("Table 2", 3, ["Masala dosa", "Filter coffee", "Filter coffee"], 34),
                ("Table 5", 4, ["Paneer sandwich", "Cold coffee", "Cold coffee", "Chocolate brownie"], 18),
                ("Terrace 1", 2, ["Cappuccino", "Cappuccino"], 9), ("Table 6", 2, [], 3)]
        seated = 0
        with tenant_context(tenant_id, owner.user_id, owner.id):
            from tasks.models import Task

            stale = Resource.objects.filter(location=location, status__in=["in_use", "needs_cleaning", "cleaning"],
                                            status_since__lt=timezone.now() - timedelta(hours=6)).exclude(id__in=open_tables)
            stale_ids = list(stale.values_list("id", flat=True))  # yesterday's tables: cleaned at closing
            Task.objects.filter(resource_id__in=stale_ids, kind="cleanup", status="open").update(
                status="done", done_at=timezone.now())
            Resource.objects.filter(id__in=stale_ids).update(status="ready", status_since=timezone.now(), guests=0,
                                                             seated_at=None, waiter=None, joined_to=None)
            perms = effective_permissions(owner.role.permissions, enabled_modules())
            items = {i.name: i for i in Item.objects.filter(is_active=True)}
            for name, guests, order, minutes in plan:
                table = Resource.objects.filter(location=location, name=name, is_active=True).first()
                if table is None or table.status != "ready" or table.id in open_tables:
                    continue
                seat(table, guests, owner, perms, waiter=waiter)
                Resource.objects.filter(id=table.id).update(
                    seated_at=timezone.now() - timedelta(minutes=minutes),
                    status_since=timezone.now() - timedelta(minutes=minutes))
                lines = [{"item": str(items[n].id), "qty": 1} for n in order if n in items]
                if lines:
                    try:
                        checkout(location=location, raw_lines=lines, membership=waiter, perms=perms, hold=True,
                                 resource=table, mode="dine_in", covers=guests)
                    except Exception as exc:  # e.g. an item sold out today
                        self.stderr.write(f"  {name}: no bill ({exc})")
                seated += 1
            dirty = Resource.objects.filter(location=location, name="Table 4", status="ready").first()
            if dirty and dirty.id not in open_tables:
                from resources.services import transition

                transition(dirty, "needs_cleaning", owner, perms)
        return f", {seated} tables seated" if seated else ""

    def _top_up(self, seed, profile, tenant_id) -> int:
        owner = Membership.objects.select_related("role", "user").filter(role__key="owner").order_by("created_at").first()
        location = Location.objects.order_by("created_at").first()
        if owner is None or location is None:
            return 0
        now = timezone.localtime()
        today = now.date()
        rnd = random.Random(f"{tenant_id}-{now:%Y%m%d%H}")
        tz = timezone.get_current_timezone()
        last = Order.objects.filter(status="paid").aggregate(m=Max("paid_at"))["m"]
        first_day = (timezone.localtime(last).date() + timedelta(days=1)) if last else today - timedelta(days=7)
        customers = list(Customer.objects.filter(visits__gt=0).order_by("-last_visit_at")[:45])
        made = 0
        with tenant_context(tenant_id, owner.user_id, owner.id):
            perms = effective_permissions(owner.role.permissions, enabled_modules())
            items = list(Item.objects.filter(is_active=True, is_combo=False).prefetch_related("variants"))
            if not items:
                return 0
            weights = [rnd.uniform(0.5, 3) for _ in items]
            day = min(first_day, today)
            while day <= today:
                hours = dict(profile["hours"])
                if day == today:  # only the hours that have already gone by
                    hours = {h: w for h, w in hours.items() if h < now.hour}
                    if not hours:
                        break
                share = sum(hours.values()) / sum(profile["hours"].values())
                target = max(1, int(profile["bills"][day.weekday()] * rnd.uniform(0.85, 1.15) * share))
                start = timezone.make_aware(datetime.combine(day, time.min), tz)
                already = Order.objects.filter(status="paid", paid_at__gte=start,
                                               paid_at__lt=start + timedelta(days=1)).count()
                for _ in range(max(0, target - already)):
                    customer = rnd.choice(customers) if customers and rnd.random() < 0.45 else None
                    lines = []
                    for item in rnd.choices(items, weights=weights, k=rnd.randint(*profile["lines"])):
                        variants = [v for v in item.variants.all() if v.is_active]
                        lines.append({"item": item.id, "variant": rnd.choice(variants).id if variants else None,
                                      "qty": 1 if item.kind == "service" else rnd.choice([1, 1, 1, 2])})
                    try:
                        made += seed._bill(rnd, location, owner, perms, lines, customer, day, list(hours),
                                           list(hours.values()), tz)
                    except Exception as exc:  # e.g. an item sold out today: skip that bill, keep going
                        self.stderr.write(f"  skipped a bill: {exc}")
                day += timedelta(days=1)
        return made
