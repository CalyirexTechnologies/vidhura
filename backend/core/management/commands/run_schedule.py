"""The scheduler: `manage.py run_schedule` runs every timed job once; `--loop 5` keeps running them every 5 minutes.

Per business: the owner's WhatsApp report at the times they picked, the end-of-day sales report by email at its time
(failed sends retried with a growing gap), the hourly store pulse email on the hour during business hours when the
owner has it on (home/pulse.py), queued campaign emails within the daily limit, after 3 am closing cash
drawers left open from an earlier day, licence renewals that have come due on To-do, and camera alert screenshots
past their retention (7 days for live cameras, 1 day for test feeds, unless the camera says otherwise).

Safe to run as often as you like, and even twice at once: every report slot is recorded once per day and every
campaign email is claimed before it is sent, so nothing goes out twice.

    python manage.py run_schedule                     # once (cron / Windows Task Scheduler every 10 minutes)
    python manage.py run_schedule --loop 5            # a long-running process, every 5 minutes
    python manage.py run_schedule --loop 5 --tenant <id> --no-whatsapp   # one business, email only (demos)
"""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from core.context import tenant_context
from tenancy.models import Tenant

log = logging.getLogger("schedule")


class Command(BaseCommand):
    help = "Run the timed jobs: daily reports (WhatsApp and email), campaign emails and the night clean-up."

    def add_arguments(self, parser):
        parser.add_argument("--loop", type=float, default=0, metavar="MINUTES",
                            help="Keep running, every this many minutes (0: run once and stop)")
        parser.add_argument("--tenant", action="append", default=[], help="Only this business (repeatable)")
        parser.add_argument("--no-whatsapp", action="store_true", help="Don't send the WhatsApp report")

    def handle(self, *args, **opts):
        every = opts["loop"]
        while True:
            started = time.monotonic()
            self.tick(opts["tenant"], whatsapp=not opts["no_whatsapp"])
            if not every:
                return
            close_old_connections()
            try:
                time.sleep(max(5.0, every * 60 - (time.monotonic() - started)))
            except KeyboardInterrupt:
                self.stdout.write("Scheduler stopped.")
                return

    def tick(self, only: list[str], whatsapp: bool = True) -> None:
        from cctv.services import cleanup_evidence
        from compliance.services import sync_all
        from home.digest import run_for_business
        from marketing.emailing import process_queue

        tenants = Tenant.objects.using("platform").values_list("id", "name")
        if only:
            tenants = tenants.filter(id__in=only)
        stamp = timezone.localtime().strftime("%Y-%m-%d %H:%M:%S")
        for tenant_id, name in tenants:
            try:
                with tenant_context(tenant_id):
                    done = run_for_business(timezone.now(), warn=self.stderr.write, whatsapp=whatsapp)
                    if renewals := sync_all():
                        done.append(f"{renewals} licence renewal{'s' if renewals > 1 else ''} added to To-do")
                    if frames := cleanup_evidence():
                        done.append(f"{frames} old camera screenshot{'s' if frames > 1 else ''} deleted")
                    q = process_queue(limit=100)
                    if any(q[k] for k in ("sent", "held", "failed", "skipped")):
                        done.append(f"campaign emails: {q['sent']} accepted, {q['held']} held, {q['failed']} failed, "
                                    f"{q['skipped']} skipped, {q['waiting']} waiting")
            except Exception as exc:  # noqa: BLE001 - one business failing must not stop the others
                log.exception("Scheduler: %s failed", name)
                done = [f"ERROR {type(exc).__name__}: {str(exc)[:200]}"]
            self.stdout.write(f"[{stamp}] {name}: {', '.join(done) or 'nothing due'}")
            self.stdout.flush()
