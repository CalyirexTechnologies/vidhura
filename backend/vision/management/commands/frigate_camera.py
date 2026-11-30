"""Add or change a CCTV (Frigate) camera for a business and map its zones to tables.

    python manage.py frigate_camera --tenant <business id> --location Indiranagar --name "Sit-out camera" \
        --frigate sitout_cam --zone "table=Table 3" --trial --audience owner --guest-min 60
"""

from django.core.management.base import BaseCommand, CommandError

from core.context import tenant_context


class Command(BaseCommand):
    help = "Add or update a Frigate camera and its zone -> table mapping for one business."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--location", required=True, help="Outlet name or id")
        parser.add_argument("--name", required=True, help="What people call the camera")
        parser.add_argument("--frigate", required=True, help="The camera's name in Frigate")
        parser.add_argument("--zone", action="append", default=[], help="zone=Table name (repeatable)")
        trial = parser.add_mutually_exclusive_group()
        trial.add_argument("--trial", dest="trial", action="store_true", default=None)
        trial.add_argument("--not-trial", dest="trial", action="store_false")
        parser.add_argument("--audience", choices=["owner", "managers", "team"])
        parser.add_argument("--guest-min", type=int, help="Seconds before a person counts as a guest (60)")

    def handle(self, *args, **o):
        from resources.models import Resource
        from tenancy.models import Location
        from vision.models import FrigateCamera, FrigateZone

        with tenant_context(o["tenant"]):
            loc = (Location.objects.filter(name__iexact=o["location"]).first()
                   or Location.objects.filter(id=o["location"] if len(o["location"]) == 36 else None).first())
            if loc is None:
                raise CommandError(f"No outlet {o['location']!r} in this business.")
            cam = FrigateCamera.objects.filter(frigate_camera=o["frigate"]).first() or FrigateCamera(
                frigate_camera=o["frigate"])
            cam.location, cam.name = loc, o["name"]
            if o["trial"] is not None:
                cam.is_trial = o["trial"]
            if o["audience"]:
                cam.audience = o["audience"]
            if o["guest_min"]:
                cam.guest_min_s = o["guest_min"]
            cam.full_clean(exclude=["tenant", "location", "cctv_camera"])
            cam.save()
            for spec in o["zone"]:
                zone, _, table = spec.partition("=")
                res = Resource.objects.filter(location=loc, name__iexact=table.strip()).first() if table else None
                if table and res is None:
                    raise CommandError(f"No table {table!r} at {loc.name}.")
                FrigateZone.objects.update_or_create(camera=cam, zone=zone.strip(), defaults={"resource": res})
            zones = ", ".join(f"{z.zone} -> {z.resource.name if z.resource else '-'}" for z in cam.zones.all())
            self.stdout.write(f"{cam.name} ({cam.frigate_camera}) at {loc.name}: trial={cam.is_trial}, "
                              f"audience={cam.audience}, guest after {cam.guest_min_s}s; zones: {zones or 'none'}")
