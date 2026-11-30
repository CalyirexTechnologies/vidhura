"""Demo trading history for the demo businesses: fictional customers and ~60 days of bills.

Gives the reports and the AI Manager real patterns to work with: busy hours and weekends, regulars,
a group of regulars who stopped coming (a win-back), a supplier cost rise (a price proposal) and a drawer
that was a little short. Deterministic (seeded). Never run against real businesses.
"""

import random
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from access.policy import effective_permissions
from catalog.models import Item, PriceChange
from catalog.services import change_cost
from core.context import tenant_context
from core.validators import gstin_check_char
from customers import services as customer_services
from customers.models import Customer
from sales import services as sales
from sales.models import CashShift, Order, Payment, SalesSettings
from tenancy.models import Location, Membership, Tenant
from tenancy.services import enabled_modules

FIRST = ["Aarav", "Ananya", "Diya", "Kavya", "Rohan", "Ishaan", "Meera", "Nikhil", "Pooja", "Rahul", "Sneha", "Arjun",
         "Divya", "Karthik", "Lakshmi", "Manoj", "Nandini", "Prakash", "Riya", "Suresh", "Tanvi", "Varun", "Yamini",
         "Zoya", "Harsha", "Bhavana", "Chetan", "Deepika", "Ganesh", "Hema"]
LAST = ["Rao", "Sharma", "Iyer", "Reddy", "Nair", "Gowda", "Kulkarni", "Shetty", "Menon", "Patil", "Hegde", "Naidu"]

# Per template: bills per weekday (Mon..Sun), busy hours with weights, the item whose cost rises, its new cost.
PROFILE = {
    "cafe": {"bills": [22, 20, 22, 24, 30, 38, 34],
             "hours": {8: 6, 9: 9, 10: 6, 11: 4, 12: 6, 13: 9, 14: 6, 15: 4, 16: 6, 17: 8, 18: 7, 19: 5, 20: 3},
             "lines": (1, 3), "cost_rise": ("Cold coffee", 7000)},
    "salon": {"bills": [6, 6, 7, 8, 10, 14, 12],
              "hours": {10: 4, 11: 6, 12: 5, 13: 3, 14: 4, 15: 5, 16: 6, 17: 7, 18: 6, 19: 4},
              "lines": (1, 2), "cost_rise": ("Facial", 64000)},
}


class Command(BaseCommand):
    help = "Create fictional customers and ~60 days of bills for the demo businesses (dev only)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=60)
        parser.add_argument("--force", action="store_true", help="Add history even if the business already has bills")

    def handle(self, *args, **opts):
        for tenant_id, name, template in Tenant.objects.using("platform").values_list("id", "name", "template"):
            if template not in PROFILE:
                continue
            with tenant_context(tenant_id):
                if Order.objects.count() > 50 and not opts["force"]:
                    self.stdout.write(f"{name}: already has history, skipped")
                    continue
                n = self._seed(tenant_id, name, template, opts["days"])
            self.stdout.write(f"{name}: {n} bills over {opts['days']} days")

    @transaction.atomic
    def _seed(self, tenant_id, name, template, days) -> int:
        rnd = random.Random(f"{tenant_id}")
        profile = PROFILE[template]
        owner = (Membership.objects.select_related("role", "user").filter(role__key="owner").order_by("created_at")
                 .first())
        with tenant_context(tenant_id, owner.user_id, owner.id):
            perms = effective_permissions(owner.role.permissions, enabled_modules())
            location = Location.objects.order_by("created_at").first()
            if not location.gstin:
                first14 = f"{location.state_code or '29'}AAACV{rnd.randint(1000, 9999)}D1Z"
                location.gstin = first14 + gstin_check_char(first14)
                location.save(update_fields=["gstin", "updated_at"])
            settings = SalesSettings.objects.first() or SalesSettings.objects.create()
            if not settings.upi_vpa:
                settings.upi_vpa, settings.upi_name = "", name  # no made-up UPI ID: real apps could pay a stranger
                settings.save()

            items = list(Item.objects.filter(is_active=True).prefetch_related("variants"))
            weights = [rnd.uniform(0.5, 3) for _ in items]

            # Fictional customers: 45 active, 8 regulars who stopped coming 5-8 weeks ago (win-back audience).
            customers = []
            for i in range(53):
                phone = f"+9199{rnd.randint(10_000_000, 99_999_999)}"
                c = customer_services.find_or_create(phone, f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                                                     opt_in=rnd.random() < 0.75 or i >= 45)
                if i % 9 == 0:
                    c.birthday_day, c.birthday_month = rnd.randint(1, 28), rnd.randint(1, 12)
                    c.save(update_fields=["birthday_day", "birthday_month", "updated_at"])
                customers.append(c)
            active, lapsed = customers[:45], customers[45:]

            today = timezone.localdate()
            tz = timezone.get_current_timezone()
            hours, hour_w = list(profile["hours"]), list(profile["hours"].values())
            cost_item_name, new_cost = profile["cost_rise"]
            count = 0
            for back in range(days, 0, -1):
                day = today - timedelta(days=back)
                if back == 20:  # the supplier puts prices up
                    item = Item.objects.filter(name=cost_item_name).first()
                    if item:
                        change = change_cost(item, new_cost, owner)
                        PriceChange.objects.filter(id=change.id).update(
                            created_at=timezone.make_aware(datetime.combine(day, time(11)), tz))
                bills = max(1, int(profile["bills"][day.weekday()] * rnd.uniform(0.8, 1.2)))
                for _ in range(bills):
                    customer = None
                    if back > 34 and rnd.random() < 0.25:
                        customer = rnd.choice(lapsed)
                    elif rnd.random() < 0.45:
                        customer = rnd.choice(active)
                    lines = []
                    for item in rnd.choices(items, weights=weights, k=rnd.randint(*profile["lines"])):
                        variants = [v for v in item.variants.all() if v.is_active]
                        lines.append({"item": item.id, "variant": rnd.choice(variants).id if variants else None,
                                      "qty": 1 if item.kind == "service" else rnd.choice([1, 1, 1, 2])})
                    count += self._bill(rnd, location, owner, perms, lines, customer, day, hours, hour_w, tz)

            # Yesterday's drawer came up a little short (for the money check).
            yesterday = today - timedelta(days=1)
            CashShift.objects.filter(location=location, status=CashShift.Status.OPEN).update(
                status=CashShift.Status.CLOSED, closed_at=timezone.now())
            shift = CashShift.objects.create(location=location, opened_by=owner, opening_float_paise=200000,
                                             status=CashShift.Status.CLOSED, expected_paise=1_486_000,
                                             counted_paise=1_481_000, closed_by=owner,
                                             closed_at=timezone.make_aware(datetime.combine(yesterday, time(22, 15)), tz))
            CashShift.objects.filter(id=shift.id).update(
                created_at=timezone.make_aware(datetime.combine(yesterday, time(8)), tz))
            for c in Customer.objects.all():
                customer_services.recalc(c)
        return count

    def _bill(self, rnd, location, owner, perms, lines, customer, day, hours, hour_w, tz) -> int:
        cart = sales.price_cart(location, lines, perms=perms)
        total = cart.totals.total_paise
        roll = rnd.random()
        method = "upi" if roll < 0.55 else "cash" if roll < 0.85 else "card" if roll < 0.95 else "udhaar"
        if method == "udhaar" and customer is None:
            method = "upi"
        order = sales.checkout(location=location, raw_lines=lines, membership=owner, perms=perms,
                               payments=[{"method": method, "amount_paise": total}],
                               customer_phone=customer.phone if customer else "",
                               customer_name=customer.name if customer else "",
                               covers=max(1, min(6, len(lines) // 2 + rnd.choice([0, 1, 1, 2]))))
        when = timezone.make_aware(datetime.combine(day, time(rnd.choices(hours, weights=hour_w)[0],
                                                                rnd.randint(0, 59))), tz)
        Order.objects.filter(id=order.id).update(created_at=when, paid_at=when, shift=None)
        Payment.objects.filter(order=order).update(created_at=when, shift=None)
        return 1
