"""Demo licences for the demo businesses (dev only; every number is fictional, starting DEMO-).

A mix of dates counted from today: a couple running out within 30 days, one already expired, the rest later, so
To-do and Home have real renewals to show. Safe to run again: a licence already there is left as it is (renewals made
in the demo stay); --reset puts the dates back.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from compliance import catalogue
from compliance.models import Licence
from compliance.services import sync_all
from core.context import tenant_context
from tenancy.models import Location, Tenant

# business name -> (kind, outlet name or None for the whole business, number, days until expiry or None, remind days)
DEMO = {
    "Morning Mist Café": [
        ("fssai", "Indiranagar", "DEMO-FSSAI-11201", 12, 60),
        ("fssai", "Koramangala", "DEMO-FSSAI-11202", 210, 60),
        ("fire_extinguisher", "Indiranagar", "DEMO-FX-0457", -3, 15),
        ("pest_control", "Koramangala", "DEMO-PC-2291", 5, 10),
        ("trade", "Indiranagar", "DEMO-TL-48810", 95, 30),
        ("trade", "Koramangala", "DEMO-TL-48811", 130, 30),
        ("music", None, "DEMO-PPL-7731", 150, 30),
        ("medical_fitness", None, "", 40, 30),
        ("rent_agreement", "Indiranagar", "", 120, 60),
        ("insurance", None, "DEMO-POL-550193", 200, 30),
        ("gst", None, "DEMO-GSTIN-29-0001", None, 0),
    ],
    "Lotus Glow Salon & Spa": [
        ("trade", "Jayanagar", "DEMO-TL-30422", 18, 30),
        ("signage", "Jayanagar", "DEMO-ADV-1180", 26, 30),
        ("fire_extinguisher", "Jayanagar", "DEMO-FX-0812", -6, 15),
        ("shop_establishment", "Jayanagar", "DEMO-SE-77031", 700, 45),
        ("insurance", None, "DEMO-POL-661044", 160, 30),
        ("rent_agreement", "Jayanagar", "", 240, 60),
        ("gst", None, "DEMO-GSTIN-29-0002", None, 0),
    ],
    "Bloom Nail Studio": [
        ("trade", "HSR Layout", "DEMO-TL-51907", 9, 30),
        ("insurance", None, "DEMO-POL-702218", 22, 30),
        ("fire_extinguisher", "HSR Layout", "DEMO-FX-0933", -2, 15),
        ("shop_establishment", "HSR Layout", "DEMO-SE-80412", 400, 45),
        ("rent_agreement", "HSR Layout", "", 300, 60),
        ("gst", None, "DEMO-GSTIN-29-0003", None, 0),
    ],
}


class Command(BaseCommand):
    help = "Add demo licences to the demo businesses and put the due renewals on To-do (dev only)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Put the demo dates back (undoes renewals)")

    def handle(self, *args, reset=False, **opts):
        names = {n.casefold(): n for n in DEMO}
        for tenant_id, name in Tenant.objects.using("platform").values_list("id", "name"):
            key = names.get(name.casefold())
            if key is None:
                continue
            with tenant_context(tenant_id):
                added, tasks = self._seed(DEMO[key], reset)
            self.stdout.write(f"{name}: {added} licences added, {tasks} renewals on To-do")

    def _seed(self, rows, reset: bool) -> tuple[int, int]:
        today = timezone.localdate()
        outlets = {loc.name: loc for loc in Location.objects.all()}
        added = 0
        for kind, outlet, number, days, remind in rows:
            location = outlets.get(outlet) if outlet else None
            if outlet and location is None:
                continue
            info = catalogue.get(kind)
            expires_on = today + timedelta(days=days) if days is not None else None
            issued_on = (expires_on - timedelta(days=round(info.months * 30.4))) if expires_on and info.months else None
            values = {"number": number, "issued_by": info.issuer, "issued_on": issued_on, "expires_on": expires_on,
                      "remind_days_before": remind}
            licence = Licence.objects.filter(kind=kind, location=location).first()
            if licence is None:
                Licence.objects.create(kind=kind, location=location, **values)
                added += 1
            elif reset:
                for field, value in values.items():
                    setattr(licence, field, value)
                licence.renewed_at = None
                licence.save()
        sync_all(today)
        return added, Licence.objects.filter(task__status="open").count()
