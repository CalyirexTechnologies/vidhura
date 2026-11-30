"""DEV ONLY: put a FAKE table visit into the QA test business, to show the CCTV screens without a real person event.

It never touches Frigate and refuses every business but the QA test one. The fake events are marked is_fake and
the visit comes out of the same rules as real ones (vision/rules.py). --clear removes them again.

    python manage.py vision_demo_visit                 # a party of 2 that sat 6 minutes ago, still seated
    python manage.py vision_demo_visit --left 2        # ... that left 2 minutes ago
    python manage.py vision_demo_visit --leave         # the fake party stands up now
    python manage.py vision_demo_visit --clear
"""

import time
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.context import tenant_context

QA_TENANT = "b02cb890-237f-43e6-9b37-7a163757669c"


class Command(BaseCommand):
    help = "DEV ONLY: inject a fake CCTV table visit into the QA test business (never the café, never Frigate)."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", default=QA_TENANT)
        parser.add_argument("--table", default="Table 3")
        parser.add_argument("--sat", type=float, default=6, help="Minutes ago the party sat (6)")
        parser.add_argument("--left", type=float, default=None, help="Minutes ago they left (default: still seated)")
        parser.add_argument("--people", type=int, default=2)
        parser.add_argument("--clear", action="store_true")
        parser.add_argument("--leave", action="store_true", help="The fake party stands up now")
        parser.add_argument("--frigate", default="sitout_cam", help="Frigate camera for the live frame")

    def handle(self, *args, **o):
        from resources.models import Resource
        from vision import services
        from vision.models import FrigateCamera, FrigateEvent, FrigateZone

        if not settings.DEBUG:
            raise CommandError("Dev only: DJANGO_DEBUG is off.")
        if o["tenant"] != QA_TENANT:
            raise CommandError("Only the QA test business may get fake visits.")
        with tenant_context(o["tenant"]):
            res = Resource.objects.filter(name__iexact=o["table"], is_active=True).first()
            if res is None:
                raise CommandError(f"No {o['table']} in the QA business.")
            # The live frame is the trial camera's (read-only); only the events behind the visit are fake.
            cam = FrigateCamera.objects.filter(frigate_camera=o["frigate"]).first() or FrigateCamera.objects.create(
                location_id=res.location_id, name="QA demo (fake visits)", frigate_camera=o["frigate"],
                is_trial=True, audience=FrigateCamera.Audience.OWNER)
            FrigateZone.objects.update_or_create(camera=cam, zone="table", defaults={"resource": res})
            if o["clear"]:
                n = FrigateEvent.objects.filter(camera=cam, is_fake=True).delete()[0]
                counts = services.recompute(cam, time.time(), hours=48)  # visits that only fake events made go too
                self.stdout.write(f"Removed {n} fake events; visits {counts}.")
                return
            now = time.time()
            if o["leave"]:
                n = FrigateEvent.objects.filter(camera=cam, is_fake=True, ended_at__isnull=True).update(
                    ended_at=services._dt(now))
                self.stdout.write(f"FAKE party stood up ({n} events closed): {services.recompute(cam, now)}")
                return
            sat = now - o["sat"] * 60
            left = None if o["left"] is None else now - o["left"] * 60
            batch = uuid.uuid4().hex[:6]
            spans = [(sat + i * 8, left) for i in range(max(1, o["people"]))]
            spans.append((sat + 45, sat + 57))  # a 12 s staff approach 45 s after they sat
            for i, (a, b) in enumerate(spans):
                FrigateEvent.objects.create(camera=cam, event_id=f"fake-{batch}-{i}", started_at=services._dt(a),
                                            ended_at=services._dt(b), zones=["table"], seen_at=services._dt(now),
                                            is_fake=True)
            counts = services.recompute(cam, now)
            self.stdout.write(f"FAKE visit on {res.name} in the QA business: {counts}")
