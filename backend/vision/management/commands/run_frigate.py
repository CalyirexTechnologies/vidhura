"""Poll Frigate for person events and keep table visits up to date (vision app).

Every active CCTV (Frigate) camera of every business: fetch new and still-running person events, store them, and
recompute the visits in the recent window. Safe to run often, and even twice at once: events are keyed by Frigate's
id and visits are reconciled under a lock on the camera, so nothing is ever doubled. If Frigate or the tunnel is
down, it says so, records it on the camera (the Cameras screen shows it) and tries again next round.

    python manage.py run_frigate                          # once
    python manage.py run_frigate --loop 5                 # every 5 seconds, until stopped
    python manage.py run_frigate --loop 5 --hours 12 --tenant <business id>
"""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from core.context import tenant_context
from tenancy.models import Tenant

log = logging.getLogger("vision")


class Command(BaseCommand):
    help = "Fetch Frigate person events and recompute table visits (once, or every --loop seconds)."

    def add_arguments(self, parser):
        parser.add_argument("--loop", type=float, default=0, metavar="SECONDS",
                            help="Keep running, every this many seconds (0: once)")
        parser.add_argument("--hours", type=float, default=12, help="Recompute visits over this many hours (12)")
        parser.add_argument("--tenant", action="append", default=[], help="Only this business (repeatable)")

    def handle(self, *args, **opts):
        every, failures = opts["loop"], 0
        while True:
            started = time.monotonic()
            try:
                ok = self.tick(opts["tenant"], opts["hours"])
                failures = 0 if ok else failures + 1
            except Exception as exc:  # noqa: BLE001 - a long-running poller must survive anything one round throws
                log.exception("run_frigate round failed")
                self.stderr.write(f"[{self.stamp()}] round failed: {type(exc).__name__}: {str(exc)[:200]}")
                failures += 1
            if not every:
                return
            close_old_connections()
            # Back off while Frigate is unreachable (up to a minute), straight back to normal when it answers.
            wait = every if not failures else min(60.0, every * (2 ** min(failures, 4)))
            try:
                time.sleep(max(0.5, wait - (time.monotonic() - started)))
            except KeyboardInterrupt:
                self.stdout.write("Frigate poller stopped.")
                return

    @staticmethod
    def tenants(only: list[str]) -> list:
        """Businesses with an active Frigate camera (the read-only platform connection sees across businesses), or
        just `only`."""
        from vision.models import FrigateCamera

        qs = Tenant.objects.using("platform").values_list("id", "name")
        if only:
            return list(qs.filter(id__in=only))
        try:
            ids = set(FrigateCamera.all_objects.using("platform").filter(is_active=True).values_list("tenant_id",
                                                                                                    flat=True))
            return list(qs.filter(id__in=ids))
        except Exception:  # noqa: BLE001 - no cross-business read: ask every business instead
            return list(qs)

    @staticmethod
    def stamp() -> str:
        return timezone.localtime().strftime("%H:%M:%S")

    def tick(self, only: list[str], hours: float) -> bool:
        from vision import services
        from vision.models import FrigateCamera

        server = None
        all_ok = True
        first = not getattr(self, "_rounds", 0)
        self._rounds = getattr(self, "_rounds", 0) + 1
        for tenant_id, name in self.tenants(only):
            with tenant_context(tenant_id):
                cams = list(FrigateCamera.objects.filter(is_active=True))
            if not cams:
                continue
            if server is None:
                server = services.server_status()
                if server.get("error"):
                    self.stderr.write(f"[{self.stamp()}] Frigate: {server['error']}")
            for cam in cams:
                try:
                    with tenant_context(tenant_id):
                        res = services.poll(cam, hours=hours, server=server)
                except Exception as exc:  # noqa: BLE001 - one camera failing must not stop the others
                    log.exception("run_frigate: %s / %s failed", name, cam.name)
                    res = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
                if not res["ok"]:
                    all_ok = False
                    self.stdout.write(f"[{self.stamp()}] {name} / {cam.name}: ERROR {res['error']}")
                elif first or res["changed"] or res["created"] or res["updated"] or res["deleted"]:
                    self.stdout.write(f"[{self.stamp()}] {name} / {cam.name}: {res['events']} events fetched, "
                                      f"{res['changed']} changed; visits +{res['created']} ~{res['updated']} "
                                      f"-{res['deleted']}")
                self.stdout.flush()
        return all_ok
