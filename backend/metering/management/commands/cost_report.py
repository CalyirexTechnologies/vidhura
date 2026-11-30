"""Platform cost report (spec §18): what each business and feature cost us, against credits charged.

Reads through the read-only `platform` DB role, the only path that can see across businesses.
    python manage.py cost_report --days 30
"""

from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Count, Sum
from django.utils import timezone

from metering import credits
from metering.models import CostEvent, CreditEntry
from tenancy.models import Tenant


def rupees(paise) -> str:
    return f"Rs {Decimal(paise or 0) / 100:,.2f}"


class Command(BaseCommand):
    help = "Cost per business, feature and provider, with credits charged and margin."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30)

    def handle(self, *args, days, **options):
        since = timezone.now() - timedelta(days=days)
        db = "platform"
        names = dict(Tenant.objects.using(db).values_list("id", "name"))
        events = CostEvent.objects.using(db).filter(created_at__gte=since)

        self.stdout.write(self.style.MIGRATE_HEADING(f"Cost, last {days} days"))
        total = events.aggregate(p=Sum("cost_inr_paise"), n=Count("id"))
        estimated = events.filter(price_verified=False).aggregate(p=Sum("cost_inr_paise"))["p"] or 0
        simulated = events.filter(simulated=True).count()
        unpriced = events.filter(price_version="unpriced").values_list("provider", "sku").distinct()
        self.stdout.write(f"  Total {rupees(total['p'])} over {total['n']} events "
                          f"({rupees(estimated)} from placeholder prices; {simulated} simulated events)")
        for provider, sku in unpriced:
            self.stdout.write(self.style.WARNING(f"  UNPRICED: {provider}/{sku} recorded at Rs 0. Add it to the price book."))

        self.stdout.write(self.style.MIGRATE_HEADING("By business"))
        by_tenant = events.values("tenant_id").annotate(p=Sum("cost_inr_paise"), n=Count("id")).order_by("-p")
        for row in by_tenant:
            used = CreditEntry.all_objects.using(db).filter(tenant_id=row["tenant_id"], kind="consume",
                                                        created_at__gte=since).aggregate(m=Sum("amount_milli"))["m"] or 0
            charged = credits.value_paise(used)  # paise, at the smallest pack's price per credit
            margin = charged - (row["p"] or 0)
            name = names.get(row["tenant_id"], "Platform (no business)") if row["tenant_id"] else "Platform (no business)"
            self.stdout.write(f"  {name:<32} cost {rupees(row['p']):>12}  credits {Decimal(-used) / 1000:>9.1f}  "
                              f"margin {rupees(margin):>12}  ({row['n']} events)")

        self.stdout.write(self.style.MIGRATE_HEADING("By feature and provider"))
        for row in events.values("feature", "provider").annotate(p=Sum("cost_inr_paise"), n=Count("id")).order_by("-p"):
            self.stdout.write(f"  {row['feature']:<22} {row['provider']:<12} {rupees(row['p']):>12}  ({row['n']} events)")
