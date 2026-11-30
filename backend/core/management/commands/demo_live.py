"""Demo day (dev only): Morning Mist Café keeps trading on its own until --until, so Home, the floor board, the
kitchen and the reports move while the presenter talks.

At the start it does what demo_refresh does: bills up to now, today's rota and clock-ins, yesterday's tables tidied.
Then, every minute during opening hours, following the café's hourly pattern, it does one of: seat a party at a free
table with a waiter; take their order (a held dine-in bill, which sends a kitchen ticket); settle a table after its
meal (UPI, cash or card), the table going to cleaning and back to ready a few minutes later; or ring up a takeaway.
Kitchen tickets move new -> preparing -> ready -> served as they would. One log line per action.

It never touches Table 1 or Table 3, or any table, bill or ticket a real person changed in the last 30 minutes, and
it never takes over a party or bill a person started. Nothing is ever sent: WhatsApp, SMS and email are off in this
process. Stop it with Ctrl+C, by creating backend/demo_live.stop, or by ending the process in backend/demo_live.pid.

    python manage.py demo_live --until 15:00
"""

import random
import sys
import time as clock
from datetime import datetime, time, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from core.context import tenant_context
from core.management import demo_kit as kit

# Bills a day (Mon..Sun) and how the day spreads over the hours: the café's own pattern (seed_sales), a little busier.
DAY_BILLS = [22, 20, 22, 24, 30, 38, 34]
HOURS = {7: 3, 8: 6, 9: 9, 10: 6, 11: 4, 12: 6, 13: 9, 14: 6, 15: 4, 16: 6, 17: 8, 18: 7, 19: 5, 20: 3, 21: 2}
DEMO_BUSIER = 1.5  # demo day: a touch busier than usual, so something happens every few minutes
DINE_IN_SHARE = 0.65
ROTA = {"kitchen": (time(7, 0), time(15, 0)), "cashier": (time(7, 30), time(15, 30)),
        "server": (time(8, 0), time(16, 0)), "helper": (time(7, 30), time(15, 30))}
# Clock-ins against the shift start: (minutes after it). One person late, one not in until mid-morning.
ARRIVALS = {"kitchen": -4, "cashier": -2, "server": 25, "helper": 70}


def hhmm(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError as exc:
        raise CommandError(f"Use HH:MM, e.g. 15:00 (got {value!r}).") from exc


class Command(BaseCommand):
    help = "Keep the demo café trading live until --until (dev only; never sends messages)."

    def add_arguments(self, parser):
        parser.add_argument("--until", default="15:00", help="Stop at this time today (HH:MM, local)")
        parser.add_argument("--opens", default="07:30", help="Opening time (HH:MM)")
        parser.add_argument("--closes", default="22:00", help="Closing time (HH:MM)")
        parser.add_argument("--business", default=kit.DEMO_BUSINESS)
        parser.add_argument("--tick", type=int, default=60, help="Seconds between ticks")
        parser.add_argument("--keep", default=",".join(kit.KEEP_TABLES), help="Tables never touched (comma separated)")
        parser.add_argument("--rehearse", action="store_true",
                            help="Run the morning and one of each action now, print them, then roll everything back")

    def handle(self, *args, **opts):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)  # ₹ in a redirected log on Windows
        base = Path(settings.BASE_DIR)
        stop_file, pid_file = base / "demo_live.stop", base / "demo_live.pid"
        today = timezone.localdate()
        until = kit.local(today, hhmm(opts["until"]).hour, hhmm(opts["until"]).minute)
        with kit.no_messages():
            try:
                tenant = kit.find_business(opts["business"])
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
            keep = tuple(n.strip() for n in opts["keep"].split(",") if n.strip())
            if opts["rehearse"]:
                return self.rehearse(tenant, keep)
            live = Live(tenant.id, opens=hhmm(opts["opens"]), closes=hhmm(opts["closes"]), keep=keep, log=self.log)
            stop_file.unlink(missing_ok=True)
            pid_file.write_text(str(__import__("os").getpid()))
            self.log(f"{tenant.name}: live until {until:%H:%M} (opens {opts['opens']}); never touching "
                     f"{', '.join(live.keep)}. Stop: create {stop_file.name} or end PID {pid_file.read_text()}.")
            try:
                live.start()
                while timezone.now() < until:
                    if stop_file.exists():
                        self.log("stop file found: stopping")
                        stop_file.unlink(missing_ok=True)
                        break
                    close_old_connections()
                    wait = live.tick()
                    clock.sleep(max(1, min(wait or opts["tick"], (until - timezone.now()).total_seconds())))
                else:
                    self.log(f"{until:%H:%M} reached: stopping. The café is left as it is.")
            except KeyboardInterrupt:
                self.log("stopped (Ctrl+C)")
            finally:
                pid_file.unlink(missing_ok=True)

    def log(self, text: str) -> None:
        self.stdout.write(f"{timezone.localtime():%H:%M:%S} {text}")
        self.stdout.flush()

    def rehearse(self, tenant, keep) -> None:
        """Everything live mode does, once, on the real data, inside one transaction that is then rolled back."""
        from django.db import transaction

        class Rollback(Exception):
            pass

        try:
            with transaction.atomic():
                live = Live(tenant.id, opens=time(0, 0), closes=time(23, 59, 59), keep=keep, log=self.log,
                            backfill=False)
                live.rate = lambda now: 0
                live.start()
                live.tick(arrive="dine")
                for party in live.parties.values():
                    party["order_after"] = 0
                live.tick(arrive="takeaway")
                for party in live.parties.values():
                    party["dwell"] = 0
                    party["seated"] -= timedelta(hours=1)
                live.tick()
                for table_id in list(live.cleaning):
                    live.cleaning[table_id] = timezone.now()
                live.tick()
                raise Rollback
        except Rollback:
            self.log("rehearsal over: everything above was rolled back")


class Live:
    """The café's day, one tick at a time. Everything it does goes through the app's own services."""

    def __init__(self, tenant_id, *, opens=time(7, 30), closes=time(22, 0), keep=kit.KEEP_TABLES, log=print,
                 rnd=None, tick_seconds: int = 60, backfill: bool = True):
        self.tenant_id = tenant_id
        self.opens, self.closes, self.keep, self.log = opens, closes, tuple(keep), log
        self.rnd = rnd or random.Random()
        self.tick_seconds = tick_seconds
        self.fill_gaps = backfill  # bills for the hours already gone by, when started late
        self.parties: dict = {}  # table id -> the party the demo seated there
        self.cleaning: dict = {}  # table id -> when the next cleaning step is due
        self.bot_events: set = set()  # ResourceEvent ids made by the demo (anything else counts as a person)
        self.ticket_marks: dict = {}  # ticket id -> updated_at the demo left it with
        self.morning_of = None
        with tenant_context(tenant_id):
            self.cast = kit.Cast()

    # ---- helpers -----------------------------------------------------------------------------------------------------
    def ctx(self, member=None):
        return kit.as_member(member) if member else tenant_context(self.tenant_id)

    def is_open(self, now) -> bool:
        t = timezone.localtime(now).time()
        return self.opens <= t < self.closes

    def _track(self, table_ids, since) -> None:
        from resources.models import ResourceEvent

        self.bot_events |= set(ResourceEvent.objects.filter(resource_id__in=list(table_ids), created_at__gte=since)
                               .values_list("id", flat=True))

    def left_alone(self, table, now) -> bool:
        """No real person has touched this table, its bills or its status in the last 30 minutes."""
        from resources.models import ResourceEvent
        from sales.models import Order

        if table.name in self.keep:
            return False
        since = now - timedelta(minutes=30)
        orders = Order.objects.filter(resource=table).filter(status="open") | Order.objects.filter(
            resource=table, updated_at__gte=since)
        if kit.touched_by_person([table.id, *orders.values_list("id", flat=True)], since):
            return False
        events = ResourceEvent.objects.filter(resource=table, created_at__gte=since).values_list("id", flat=True)
        return all(e in self.bot_events for e in events)

    def on_duty(self, members, now):
        """Of these people, those clocked in now (everyone, if nobody is in yet)."""
        from people.services import last_event

        today = timezone.localdate(now)
        here = [m for m in members if (e := last_event(m, today)) is not None and e.kind == "in"]
        return here or list(members)

    def waiter(self, now):
        here = self.on_duty(self.cast.waiters, now)
        weights = [3 if m.role.key == "server" else 2 for m in here]
        return self.rnd.choices(here, weights=weights)[0]

    @staticmethod
    def bot_order(order) -> bool:
        """A bill no person has ever touched through the app (made by the demo or a seed)."""
        return not kit.touched_by_person([order.id], order.created_at - timedelta(days=1))

    # ---- the start ---------------------------------------------------------------------------------------------------
    def start(self) -> None:
        """Bring the café up to now, and take back any parties the demo seated before a restart."""
        from resources.models import Resource
        from sales.models import Order

        now = timezone.now()
        with self.ctx():
            if self.is_open(now) or timezone.localtime(now).time() >= self.closes:
                self.morning(now)
            for table in Resource.objects.filter(location=self.cast.location, is_active=True, kind="table",
                                                 status="in_use").exclude(name__in=self.keep):
                orders = list(Order.objects.filter(resource=table, status="open"))
                if not all(self.bot_order(o) for o in orders) or table.seated_at is None:
                    continue
                seated_for = (now - table.seated_at).total_seconds() / 60
                self.parties[table.id] = {"seated": table.seated_at, "covers": table.guests or 2,
                                          "order_after": 0 if orders else 3,
                                          "dwell": max(seated_for + 5, kit.dwell_minutes(self.rnd, table.guests or 2,
                                                                                         timezone.localtime(now).hour)),
                                          "waiter": table.waiter if table.waiter_id else self.cast.waiter(self.rnd),
                                          "order": orders[0].id if orders else None}
            if self.parties:
                self.log(f"picked up {len(self.parties)} parties already seated by the demo")

    def morning(self, now) -> None:
        """Once a day: yesterday tidied, the drawer counted and opened, the rota set, bills up to now."""
        today = timezone.localdate(now)
        if self.morning_of == today:
            return
        self.morning_of = today
        from home.digest import close_stale_drawers
        from people.models import Shift
        from sales.services import open_drawer, open_shift_for

        since = timezone.now()
        with self.ctx(self.cast.cashier):
            tidied = kit.tidy_floor(self.cast, keep=self.keep, log=self.log)
            self._track([t.id for t in kit.dining_tables(self.cast.location)], since)
            closed = close_stale_drawers()
            if closed:
                self.log(f"yesterday's drawer closed ({closed})")
            if open_shift_for(self.cast.location) is None:
                open_drawer(self.cast.location, 200000, self.cast.cashier)
                self.log(f"drawer opened by {self.cast.cashier.user.name} with ₹2,000 float")
        with self.ctx():
            made = 0
            for m in self.cast.staff:
                hours = ROTA.get(m.role.key)
                if hours and not Shift.objects.filter(membership=m, day=today).exists():
                    Shift.objects.create(membership=m, location=self.cast.location, day=today, start=hours[0],
                                         end=hours[1])
                    made += 1
            if made:
                self.log(f"rota: {made} shifts added for today")
        added = self.backfill(now) if self.fill_gaps else 0
        self.log(f"morning: {tidied} stale tables/bills tidied, {added} bills added up to now")

    def backfill(self, now) -> int:
        """Bills for the part of today that has already gone by (when started late), at their times."""
        from sales.models import Order

        local_now = timezone.localtime(now)
        today = local_now.date()
        opened = kit.local(today, self.opens.hour, self.opens.minute)
        if now - opened < timedelta(minutes=30):
            return 0
        with self.ctx():
            start, end = kit.day_bounds(today)
            have = Order.objects.filter(location=self.cast.location, status="paid", paid_at__gte=start,
                                        paid_at__lt=end).count()
            want = int(sum(self.rate(kit.local(today, h, 30)) for h in range(self.opens.hour, local_now.hour)))
            menu, tables, made = kit.Menu(), kit.dining_tables(self.cast.location), 0
            regulars, _ = kit.demo_customers(self.rnd)
            for _ in range(max(0, want - have)):
                when = opened + (now - timedelta(minutes=20) - opened) * self.rnd.random()
                hour = timezone.localtime(when).hour
                dine = self.rnd.random() < DINE_IN_SHARE
                covers = self.rnd.choice([1, 2, 2, 3]) if dine else 1
                table = self.rnd.choice([t for t in tables if t.name not in self.keep]) if dine and tables else None
                try:
                    kit.ring_up(self.cast, member=self.cast.waiter(self.rnd) if table else self.cast.cashier,
                                lines=menu.party(self.rnd, covers, hour, takeaway=table is None),
                                mode="dine_in" if table else "takeaway", covers=covers if table else 1,
                                customer=self.rnd.choice(regulars) if regulars and self.rnd.random() < 0.4 else None,
                                method=kit.pay_method(self.rnd), table=table, when=when, rnd=self.rnd,
                                opened=when - timedelta(minutes=kit.dwell_minutes(self.rnd, covers, hour)))
                    made += 1
                except Exception as exc:  # noqa: BLE001
                    self.log(f"  skipped a back-filled bill: {exc}")
        return made

    # ---- one tick ----------------------------------------------------------------------------------------------------
    def rate(self, now) -> float:
        """Expected new parties (bills) an hour right now."""
        local_now = timezone.localtime(now)
        per_day = DAY_BILLS[local_now.weekday()] * DEMO_BUSIER
        return per_day * HOURS.get(local_now.hour, 0) / sum(HOURS.values())

    def tick(self, now=None, *, arrive=None) -> int | None:
        """One minute of the café. Returns seconds to wait before the next tick. `arrive` forces an arrival
        ('dine' or 'takeaway') for tests."""
        now = now or timezone.now()
        if not self.is_open(now):
            local_now = timezone.localtime(now)
            opens = kit.local(local_now.date(), self.opens.hour, self.opens.minute)
            if local_now.time() >= self.closes:
                opens += timedelta(days=1)
            return int(min(60, max(5, (opens - now).total_seconds())))  # closed: wait for opening
        steps = [self.morning, self.clock_ins, self.kitchen, self.cleaning_steps, self.take_orders, self.settle_up]
        for step in steps:
            try:
                with self.ctx():
                    step(now)
            except Exception as exc:  # noqa: BLE001 - one odd step must not stop the demo
                self.log(f"  {step.__name__} failed: {exc}")
        try:
            with self.ctx():
                self.arrivals(now, force=arrive)
        except Exception as exc:  # noqa: BLE001
            self.log(f"  arrival failed: {exc}")
        return self.tick_seconds

    def clock_ins(self, now) -> None:
        from people.models import ClockEvent, Shift
        from people.services import clock, last_event

        today = timezone.localdate(now)
        for shift in Shift.objects.filter(day=today, location=self.cast.location).select_related("membership__user",
                                                                                                "membership__role"):
            m = shift.membership
            if m.id not in {s.id for s in self.cast.staff} or last_event(m, today) is not None:
                continue
            due = kit.local(today, shift.start.hour, shift.start.minute) + timedelta(
                minutes=ARRIVALS.get(m.role.key, 0))
            if now < due:
                continue
            with self.ctx(m):
                event = clock(m, self.cast.location, ClockEvent.Kind.IN, source=ClockEvent.Source.COUNTER)
                if now - due > timedelta(minutes=2):  # started late: they came in at their usual time
                    ClockEvent.objects.filter(id=event.id).update(at=due)
            late = (min(now, due) - kit.local(today, shift.start.hour, shift.start.minute)).total_seconds() // 60
            self.log(f"{m.user.name} clocked in" + (f" ({late:.0f} min late)" if late > 10 else ""))

    def kitchen(self, now) -> None:
        """The demo's own tickets move along: new -> preparing -> ready -> served."""
        from sales.models import KitchenTicket
        from sales.services import advance_ticket

        since = now - timedelta(minutes=30)
        for ticket in KitchenTicket.objects.filter(location=self.cast.location, created_at__gte=now - timedelta(
                hours=12)).exclude(status__in=["served", "cancelled"]).select_related("order", "order__resource"):
            mark = self.ticket_marks.get(ticket.id)
            if ticket.updated_at >= since and mark != ticket.updated_at:
                continue  # a person moved it (or the demo restarted): leave it for half an hour
            if not self.bot_order(ticket.order) or (ticket.order.resource and ticket.order.resource.name in self.keep):
                continue
            r = random.Random(str(ticket.id))
            cooked = r.randint(7, 13)
            times = {"new": r.randint(1, 3), "preparing": cooked, "ready": cooked + r.randint(2, 4)}
            if now - ticket.created_at < timedelta(minutes=times[ticket.status]):
                continue
            try:
                with self.ctx(self.cast.cook):
                    advance_ticket(ticket)
            except Exception as exc:  # noqa: BLE001
                self.log(f"  KOT {ticket.number}: couldn't move it ({exc})")
                continue
            self.ticket_marks[ticket.id] = ticket.updated_at
            where = ticket.order.resource.name if ticket.order.resource_id else f"token {ticket.order.token or '-'}"
            self.log(f"KOT {ticket.number} ({where}): {ticket.status}")

    def cleaning_steps(self, now) -> None:
        from resources.models import Resource
        from resources.services import transition

        helpers = [m for m in self.cast.staff if m.role.key == "helper"]
        helper = next(iter(self.on_duty(helpers, now)), None) if helpers else None
        if helper is not None and helper not in self.on_duty(self.cast.staff, now):
            helper = None  # not in yet: whoever is serving cleans
        for table in Resource.objects.filter(location=self.cast.location, is_active=True,
                                             status__in=["needs_cleaning", "cleaning"]):
            if table.id not in self.cleaning:
                if self.left_alone(table, now):  # e.g. left dirty before a restart: the demo takes it on
                    self.cleaning[table.id] = now + timedelta(minutes=self.rnd.randint(1, 3))
                continue
            if now < self.cleaning[table.id]:
                continue
            if not self.left_alone(table, now):
                self.cleaning.pop(table.id, None)
                continue
            who = helper or self.waiter(now)
            since = timezone.now()
            try:
                with self.ctx(who):
                    to = "cleaning" if table.status == "needs_cleaning" else "ready"
                    transition(table, to, who, self.cast.perms)
            except Exception as exc:  # noqa: BLE001
                self.log(f"  {table.name}: couldn't clean it ({exc})")
                self.cleaning.pop(table.id, None)
                continue
            self._track([table.id], since)
            if to == "cleaning":
                self.cleaning[table.id] = now + timedelta(minutes=max(2, table.cleanup_minutes or 3))
                self.log(f"{table.name}: being cleaned by {who.user.name}")
            else:
                self.cleaning.pop(table.id, None)
                self.log(f"{table.name}: clean and ready")

    def take_orders(self, now) -> None:
        """Parties seated a few minutes ago order: a held dine-in bill, and its ticket goes to the kitchen."""
        from resources.models import Resource
        from sales.services import send_to_kitchen

        for table_id, party in list(self.parties.items()):
            if party["order"] or now - party["seated"] < timedelta(minutes=party["order_after"]):
                continue
            table = Resource.objects.filter(id=table_id).first()
            if table is None or table.status != "in_use" or not self.left_alone(table, now):
                self.parties.pop(table_id, None)  # a person took over: hands off
                continue
            hour = timezone.localtime(now).hour
            lines = kit.Menu(now).party(self.rnd, party["covers"], hour)
            waiter = party["waiter"]
            since = timezone.now()
            try:
                with self.ctx(waiter):
                    order = kit.ring_up(self.cast, member=waiter, lines=lines, mode="dine_in", covers=party["covers"],
                                        hold=True, table=table, rnd=self.rnd)
                    ticket = send_to_kitchen(order, waiter)
            except Exception as exc:  # noqa: BLE001 - e.g. a dish just sold out: they order again next minute
                self.log(f"  {table.name}: order not taken ({exc})")
                continue
            self.ticket_marks[ticket.id] = ticket.updated_at
            self._track([table.id], since)
            party["order"] = order.id
            dishes = ", ".join(f"{li.qty.normalize():g} x {li.name}" for li in order.lines.all())
            self.log(f"{table.name}: order taken by {waiter.user.name}, {kit.money(order.total_paise)}, "
                     f"KOT {ticket.number} ({dishes})")

    def settle_up(self, now) -> None:
        """Parties who have eaten pay; the table goes to cleaning."""
        from resources.models import Resource
        from sales.models import Order

        for table_id, party in list(self.parties.items()):
            if not party["order"] or now - party["seated"] < timedelta(minutes=party["dwell"]):
                continue
            order = Order.objects.filter(id=party["order"]).first()
            table = Resource.objects.filter(id=table_id).first()
            if order is None or table is None or order.status != "open":
                self.parties.pop(table_id, None)  # settled or cancelled by a person
                continue
            if not self.left_alone(table, now) or not self.bot_order(order):
                self.parties.pop(table_id, None)
                continue
            if order.tickets.exclude(status__in=["served", "cancelled"]).exists() and \
                    now - party["seated"] < timedelta(minutes=party["dwell"] + 20):
                continue  # still eating what just came out
            since = timezone.now()
            try:
                text = self.pay(order, party["waiter"], table)
            except Exception as exc:  # noqa: BLE001
                self.log(f"  {table.name}: payment not taken ({exc})")
                continue
            self._track([table.id], since)
            self.parties.pop(table_id, None)
            self.cleaning[table.id] = now + timedelta(minutes=self.rnd.randint(2, 4))
            self.log(f"{table.name}: {text}; table needs cleaning")

    def pay(self, order, member, table=None) -> str:
        """Take payment on a held bill: UPI, cash or card; a regular sometimes gives their number for points."""
        from loyalty.models import Entry
        from sales import services as sales

        regulars, _ = kit.demo_customers(self.rnd)
        customer = self.rnd.choice(regulars) if regulars and self.rnd.random() < 0.45 else None
        lines = kit.order_lines(order)
        redeem = 0
        if customer is not None and self.rnd.random() < 0.12:
            from loyalty.services import balance, program

            p = program()
            if p.is_active and balance(customer) >= p.min_redeem_points + 50:
                redeem = p.min_redeem_points
        method = kit.pay_method(self.rnd)
        with self.ctx(member):
            already = frozenset(li["item"] for li in lines)
            try:
                total = sales.price_cart(self.cast.location, lines, perms=self.cast.perms, redeem_points=redeem,
                                         customer=customer, already_on_bill=already).totals.total_paise
            except Exception:  # noqa: BLE001 - points can't cover this bill: pay without them
                redeem = 0
                total = sales.price_cart(self.cast.location, lines, perms=self.cast.perms,
                                         already_on_bill=already).totals.total_paise
            payment = {"method": method, "amount_paise": total}
            if method == "cash":
                payment["tendered_paise"] = kit.tendered(total, self.rnd)
            sales.checkout(location=self.cast.location, raw_lines=lines, membership=member, perms=self.cast.perms,
                           order=order, payments=[payment], resource=table, mode=order.mode, channel=order.channel,
                           covers=order.covers, redeem_points=redeem,
                           customer_phone=customer.phone if customer else "",
                           customer_name=customer.name if customer else "")
            earned = sum(e.points for e in Entry.objects.filter(order=order, kind="earn"))
        who = f", {customer.name} +{earned} points" if customer else ""
        used = f", {redeem} points used" if redeem else ""
        return f"paid {kit.money(total)} by {method.upper() if method == 'upi' else method}{who}{used}"

    def arrivals(self, now, force=None) -> None:
        expected = self.rate(now) * self.tick_seconds / 3600
        if force is None and self.rnd.random() >= expected:
            return
        free = self.free_tables(now)
        dine = force == "dine" or (force is None and free and self.rnd.random() < DINE_IN_SHARE)
        if dine and free:
            self.seat(now, free)
        else:
            self.takeaway(now)

    def free_tables(self, now) -> list:
        from resources.models import Resource
        from sales.models import Order

        with self.ctx():
            busy = set(Order.objects.filter(location=self.cast.location, status="open", resource__isnull=False)
                       .values_list("resource_id", flat=True))
            return [t for t in Resource.objects.select_related("floor").filter(
                location=self.cast.location, kind="table", is_active=True, status="ready", joined_to__isnull=True)
                    if t.id not in busy and t.id not in self.parties and self.left_alone(t, now)]

    def seat(self, now, free) -> None:
        from resources.services import seat

        hour = timezone.localtime(now).hour
        weights = [kit.table_weight(t, hour, 1) for t in free]
        table = self.rnd.choices(free, weights=weights)[0]
        covers = self.rnd.choices([1, 2], weights=[35, 65])[0] if table.capacity <= 2 else \
            self.rnd.choices([1, 2, 3, 4], weights=[15, 45, 25, 15])[0]
        waiter = self.waiter(now)
        since = timezone.now()
        with self.ctx(waiter):
            seat(table, covers, waiter, self.cast.perms, waiter=waiter)
        self._track([table.id], since)
        self.parties[table.id] = {"seated": now, "covers": covers, "order_after": self.rnd.randint(2, 5),
                                  "dwell": kit.dwell_minutes(self.rnd, covers, hour, table), "waiter": waiter,
                                  "order": None}
        self.log(f"{table.name}: {covers} seated, {waiter.user.name} serving")

    def takeaway(self, now) -> None:
        from sales.services import send_to_kitchen

        hour = timezone.localtime(now).hour
        lines = kit.Menu(now).party(self.rnd, 1, hour, takeaway=True)
        member = self.cast.cashier if self.cast.cashier in self.on_duty([self.cast.cashier], now) else self.waiter(now)
        with self.ctx(member):  # one transaction: the order, its ticket and the payment, or nothing
            order = kit.ring_up(self.cast, member=member, lines=lines, mode="takeaway", covers=1, hold=True,
                                rnd=self.rnd)
            ticket = send_to_kitchen(order, member)
            order.refresh_from_db()
            text = self.pay(order, member)
        self.ticket_marks[ticket.id] = ticket.updated_at
        dishes = ", ".join(f"{li.qty.normalize():g} x {li.name}" for li in order.lines.all())
        self.log(f"takeaway token {order.token or '-'}: {text}, KOT {ticket.number} ({dishes})")
