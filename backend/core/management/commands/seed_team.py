"""Demo rota and today's clock-ins for the demo businesses (dev only, fictional).

Gives the attendance board and the AI Manager something real to show: this week's shifts, someone in on
time, someone late and someone not in yet. Run again any day to refresh today's picture.
"""

from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.context import tenant_context
from people.models import ClockEvent, Shift
from tenancy.models import Location, Membership, Tenant


class Command(BaseCommand):
    help = "Create this week's demo shifts and today's demo clock-ins (dev only)."

    def handle(self, *args, **opts):
        for tenant_id, name in Tenant.objects.using("platform").values_list("id", "name"):
            with tenant_context(tenant_id):
                n = self._seed()
            self.stdout.write(f"{name}: {n} people on the rota")

    def _seed(self) -> int:
        tz = timezone.get_current_timezone()
        now = timezone.localtime()
        today = now.date()
        monday = today - timedelta(days=today.weekday())
        location = Location.objects.order_by("created_at").first()
        staff = list(Membership.objects.filter(status=Membership.Status.ACTIVE)
                     .exclude(role__key__in=["owner", "accountant", "viewer"]).select_related("user", "role")
                     .order_by("created_at"))
        # Today's shift started 3 hours ago, so the board shows in / late / not in yet right now.
        start_today = (now - timedelta(hours=3)).replace(minute=0, second=0, microsecond=0)
        for i, member in enumerate(staff):
            for d in range(7):
                day = monday + timedelta(days=d)
                if d == 6 and i % 2:  # alternate Sundays off
                    continue
                if day == today:
                    start, end = start_today.time(), min(start_today + timedelta(hours=8), now.replace(hour=23, minute=0)).time()
                else:
                    start, end = time(9 + (i % 2), 0), time(17 + (i % 2), 0)
                Shift.objects.update_or_create(membership=member, day=day, start=start,
                                               defaults={"location": location, "end": end})
        ClockEvent.objects.filter(at__date=today).delete()
        for i, member in enumerate(staff):
            if i % 3 == 0:  # on time
                at = start_today + timedelta(minutes=3)
            elif i % 3 == 1:  # 25 minutes late
                at = start_today + timedelta(minutes=25)
            else:
                continue  # not in yet
            ClockEvent.objects.create(membership=member, location=location, kind=ClockEvent.Kind.IN,
                                      at=timezone.make_aware(datetime.combine(today, at.time()), tz),
                                      source=ClockEvent.Source.COUNTER)
        return len(staff)
