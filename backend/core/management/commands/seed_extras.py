"""Demo data for the newer modules (dev only, everything fictional), so every demo moment has something real to show.

Per business: two more team members in the café, seven weeks of attendance with a few late days and a leave,
pay set for everyone and last month's salaries paid into Expenses; stock purchases shown in Expenses (replacing
the hand-typed supplies rows); a loyalty programme with points earned on past bills; offers, two WhatsApp campaigns
and an influencer with their results and costs in Expenses; a post from the studio; cameras with today's checks;
and a sample Google listing with made-up reviews. Run after seed_demo, seed_sales, seed_team, seed_money and
seed_stock. Safe to run again: it replaces what it made before.
"""

import random
import shutil
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db.models import Count, Sum
from django.utils import timezone

from access.models import Role
from accounts.models import User
from cctv.models import Camera, Check
from core.context import tenant_context
from customers.models import Customer
from integrations.models import GooglePlace
from inventory.models import Purchase
from loyalty.models import Entry, Program
from marketing.models import Campaign, CampaignRecipient, Influencer, Offer, Post
from money.models import Expense, RecurringExpense
from people.models import ClockEvent, LeaveRequest, LeaveType, PayProfile, Shift
from sales.models import Order
from tenancy.models import Location, Membership, MembershipLocation, Tenant

EXTRA_CAFE_STAFF = [("+919000010004", "Suresh B", "kitchen", "Cook"), ("+919000010005", "Meena P", "server", "Server")]
PAY = {"location_manager": ("monthly", 1_500_000), "cashier": ("monthly", 1_100_000), "kitchen": ("monthly", 1_200_000),
       "server": ("hourly", 5_500), "helper": ("daily", 38_000), "service_staff": ("monthly", 1_400_000),
       "front_desk": ("monthly", 1_000_000), "team_member": ("monthly", 1_000_000)}
SUPPLY_VENDORS = {"Metro Cash & Carry", "Nandini Milk Parlour", "Krishna Vegetables", "PackRight Supplies"}
REVIEWS = [
    (5, "2 days ago", "Ananya", "The filter coffee here is the real thing, and the masala dosa is crisp every time. "
                                "Staff remember my order now."),
    (2, "4 days ago", "Vikram", "Waited almost 25 minutes for a dosa on Saturday morning. Food was good but the "
                                "wait was too long and nobody told us."),
    (4, "a week ago", "Shruthi", "Lovely quiet place to work in the afternoon. Wish there was a little more seating "
                                 "near the window."),
    (5, "2 weeks ago", "Arjun", "Best paneer sandwich in Indiranagar. Fair prices."),
    (3, "3 weeks ago", "Divya", "Cappuccino was a bit weak this time. The brownie made up for it."),
]


def _at(day, hh, mm=0):
    return timezone.make_aware(datetime.combine(day, time(hh, mm)), timezone.get_current_timezone())


class Command(BaseCommand):
    help = "Seed loyalty, marketing, cameras, reviews, attendance, pay and linked expenses for the demo (dev only)."

    def handle(self, *args, **opts):
        random.seed(21)
        for tenant_id, name, template in Tenant.objects.using("platform").values_list("id", "name", "template"):
            with tenant_context(tenant_id):
                self.stdout.write(f"{name}: " + self._seed(template))

    # ------------------------------------------------------------------------------------------------------------------
    def _seed(self, template: str) -> str:
        owner = Membership.objects.filter(role__key="owner").select_related("user").first()
        location = Location.objects.filter(is_active=True).order_by("created_at").first()
        if owner is None or location is None:
            return "skipped"
        perms = frozenset({"money.expenses.manage", "money.expenses.approve", "people.pay.view"})
        done = []
        if template == "cafe":
            done.append(self._extra_staff(location))
            done.append(self._floors(location))
        done.append(self._attendance(location, owner))
        done.append(self._pay(owner, perms))
        done.append(self._purchase_expenses(owner))
        done.append(self._loyalty())
        done.append(self._marketing(template, owner, location))
        done.append(self._cameras(template, location, owner))
        if template == "cafe":
            done.append(self._google(location))
        done.append(self._feedback(template))
        done.append(self._stock_extras(template))
        done.append(self._covers())
        done.append(self._checklists(location, template))
        done.append(self._ca_data(template))
        done.append(self._ads(template))
        done.append(self._drawers(owner))
        if template == "salon":
            done.append(self._commission(owner))
        return ", ".join(x for x in done if x)

    def _feedback(self, template: str) -> str:
        """'Rate your visit' answers from the last three weeks: mostly happy, a couple to fix."""
        from feedback.models import Feedback

        Feedback.objects.all().delete()
        today = timezone.localdate()
        orders = list(Order.objects.filter(status="paid", customer__isnull=False,
                                           paid_at__gte=_at(today - timedelta(days=21), 0)).order_by("?")[:45])
        happy = ["Lovely food and quick service.", "The filter coffee is the best around.", "Friendly staff.",
                 "Clean place, good value.", "", "", "Will come again with family."] if template == "cafe" else [
                 "Loved my haircut.", "Very relaxing facial.", "Staff were warm and on time.", "", ""]
        meh = ["Food was fine but a bit slow.", "Music was too loud."] if template == "cafe" else [
            "Had to wait 15 minutes past my slot."]
        bad = ["Dosa came cold and we waited 25 minutes.", "Bill had an item we didn't order."] if template == "cafe"             else ["Hair colour came out darker than I asked."]
        n = 0
        for o in orders:
            roll = random.random()
            rating = 5 if roll < 0.55 else 4 if roll < 0.85 else 3 if roll < 0.93 else 2 if roll < 0.98 else 1
            comment = random.choice(happy) if rating >= 4 else random.choice(meh) if rating == 3 else random.choice(bad)
            status = "resolved" if rating <= 3 else "seen"
            f = Feedback.objects.create(order=o, customer_id=o.customer_id, location_id=o.location_id, rating=rating,
                                        comment=comment, went_to_google=rating >= 4 and random.random() < 0.55,
                                        status=status, reply="Called and apologised; next visit on us." if rating <= 3 else "")
            Feedback.objects.filter(id=f.id).update(created_at=o.paid_at + timedelta(hours=2))
            n += 1
        # Two unhappy visits from the last two days, still to fix (they show on Home).
        recent = list(Order.objects.filter(status="paid", customer__isnull=False, feedback__isnull=True,
                                           paid_at__gte=_at(today - timedelta(days=2), 0)).order_by("-paid_at")[:2])
        for o, (rating, comment) in zip(recent, [(2, bad[0]), (3, meh[0])], strict=False):
            f = Feedback.objects.create(order=o, customer_id=o.customer_id, location_id=o.location_id, rating=rating,
                                        comment=comment)
            Feedback.objects.filter(id=f.id).update(created_at=o.paid_at + timedelta(hours=1))
            n += 1
        return f"{n} feedback"

    def _stock_extras(self, template: str) -> str:
        """Delivery days and cut-offs for suppliers; shelf life and expiry dates for perishables."""
        from inventory.models import PurchaseLine, StockItem, Supplier

        days = {"Metro Cash & Carry": ([0, 3], time(18, 0)), "PackRight Supplies": ([2], time(17, 0)),
                "Krishna Vegetables": ([], time(20, 0)), "Nandini Milk Parlour": ([], time(21, 0)),
                "Lakme Pro Distributor": ([1, 4], time(16, 0)), "Beauty Mart Wholesale": ([2, 5], time(17, 0)),
                "Glamour Nail Supplies": ([3], time(15, 0))}
        for s in Supplier.objects.all():
            if s.name in days:
                s.delivery_days, s.order_cutoff = days[s.name]
                s.save(update_fields=["delivery_days", "order_cutoff", "updated_at"])
        life = {"Milk": 2, "Paneer": 5, "Dosa batter": 3, "Bread": 3, "Butter": 30, "Potato": 14, "Onion": 14,
                "Puff pastry sheets": 60, "Facial kit": 365, "Hair colour": 540}
        n = 0
        for item in StockItem.objects.filter(name__in=list(life)):
            item.shelf_life_days = life[item.name]
            item.save(update_fields=["shelf_life_days", "updated_at"])
            for ln in PurchaseLine.objects.filter(stock_item=item, purchase__status="posted").select_related("purchase"):
                ln.expiry_on = ln.purchase.invoice_date + timedelta(days=life[item.name])
                ln.save(update_fields=["expiry_on", "updated_at"])
                n += 1
        return f"expiry on {n} batches"

    def _extra_staff(self, location) -> str:
        made = 0
        for phone, name, role_key, title in EXTRA_CAFE_STAFF:
            user = User.objects.filter(phone=phone).first() or User.objects.create_user(phone, name=name)
            if Membership.objects.filter(user=user).exists():
                continue
            role = Role.objects.filter(key=role_key).first()
            if role is None:
                continue
            m = Membership.objects.create(user=user, role=role, title=title, all_locations=False,
                                          pin_hash=make_password("1357"))
            MembershipLocation.objects.create(membership=m, location=location)
            made += 1
        return f"{made} more staff" if made else ""

    def _floors(self, location) -> str:
        """The café's six tables on the ground floor, and four two-seaters on the terrace."""
        from resources.models import Floor, Resource

        ground = (Floor.objects.filter(location=location, name="Ground floor", is_active=True).first()
                  or Floor.objects.create(location=location, name="Ground floor", position=0))
        Resource.objects.filter(location=location, kind="table", floor__isnull=True).exclude(
            name__startswith="Terrace").update(floor=ground)
        if Floor.objects.filter(location=location, name="Terrace", is_active=True).exists():
            return ""
        terrace = Floor.objects.create(location=location, name="Terrace", position=1)
        last = Resource.objects.filter(location=location).order_by("-position").first()
        start = (last.position if last else 0) + 1
        for n in range(1, 5):
            Resource.objects.get_or_create(location=location, name=f"Terrace {n}", defaults={
                "kind": "table", "capacity": 2, "cleanup_minutes": 3, "position": start + n, "floor": terrace})
        return "floors: Ground floor + Terrace"

    def _checklists(self, location, template) -> str:
        """Safe ranges and photos on the starter lists, two library lists, and two weeks of them being done."""
        from tasks.models import Checklist, ChecklistItem, Task, TaskItem
        from tasks.services import _copy_items, out_of_range
        from tasks.starter import LIBRARY, install_template

        rules = {"Fridge °C": (1, 4, True), "Freezer °C": (-22, -15, True)}
        for item in ChecklistItem.objects.filter(reading_label__in=list(rules)):
            lo, hi, crit = rules[item.reading_label]
            ChecklistItem.objects.filter(id=item.id).update(reading_min=lo, reading_max=hi, critical=crit)
        ChecklistItem.objects.filter(text__in=["Clean kitchen surfaces and equipment",
                                               "Switch off gas, lights and equipment"]).update(photo_required=True)
        ChecklistItem.objects.filter(text__startswith="Check gas").update(critical=True)
        Checklist.objects.filter(name="Closing").update(needs_signoff=True)
        for key in (["fssai_daily", "temperatures"] if template == "cafe" else ["salon_hygiene"]):
            if not Checklist.objects.filter(name=LIBRARY[key]["name"]).exists():
                install_template(key)
        if Task.objects.filter(kind="checklist", run_date__lt=timezone.localdate()).exists():
            return "checklists: ranges set"
        rnd = random.Random(11)
        staff = self._staff() or [None]
        today, made = timezone.localdate(), 0
        for back in range(14, 0, -1):
            day = today - timedelta(days=back)
            for cl in Checklist.objects.filter(is_active=True, recurrence="daily").prefetch_related("items"):
                if rnd.random() < 0.06:
                    continue  # forgotten that day: shows as missed
                due = _at(day, cl.due_time.hour, cl.due_time.minute) if cl.due_time else _at(day, 12)
                late = rnd.random() < 0.15
                done_at = due + timedelta(minutes=rnd.randint(45, 120) if late else -rnd.randint(5, 40))
                t = Task.objects.create(kind="checklist", title=cl.name, location=location, checklist=cl, run_date=day,
                                        due_at=due, assignee_role=cl.assignee_role, grace_minutes=cl.grace_minutes,
                                        needs_signoff=cl.needs_signoff, status="done", done_by=rnd.choice(staff),
                                        done_at=done_at, late=late,
                                        signed_off_at=done_at + timedelta(minutes=30) if cl.needs_signoff else None)
                _copy_items(t, cl)
                for it in TaskItem.objects.filter(task=t):
                    it.done, it.done_at = True, done_at
                    if it.reading_label:
                        lo = float(it.reading_min) if it.reading_min is not None else 0
                        hi = float(it.reading_max) if it.reading_max is not None else lo + 10
                        val = rnd.uniform(lo, hi)
                        if back == 3 and "Fridge" in (it.reading_label + it.text):
                            val = 6.5  # the day the fridge door was left open
                        it.reading = f"{val:.1f}"
                        note = out_of_range(it)
                        it.problem, it.problem_note = bool(note), note
                    it.save()
                made += 1
        return f"checklists: {made} past runs"

    def _commission(self, owner) -> str:
        """Salons: who did each service (stylists and the owner), and the stylists' commission on it."""
        from people.models import PayProfile
        from sales.models import OrderLine

        stylists = list(Membership.objects.filter(status="active", role__key="service_staff").select_related("user"))
        if not stylists:
            return ""
        doers = [*stylists, owner]
        weights = [3] * len(stylists) + [2]
        rnd = random.Random(23)
        todo = list(OrderLine.objects.filter(kind="service", staff__isnull=True, order__status="paid")
                    .values_list("id", flat=True))
        for line_id in todo:
            OrderLine.objects.filter(id=line_id).update(staff=rnd.choices(doers, weights=weights)[0])
        for m in stylists:
            PayProfile.objects.update_or_create(membership=m, defaults={"commission_pct": 30}) if PayProfile.objects.filter(
                membership=m).exists() else PayProfile.objects.create(membership=m, basis="monthly",
                                                                      amount_paise=1_200_000, commission_pct=30)
        return f"commission: {len(todo)} services by {len(doers)} people, stylists on 30%"

    def _drawers(self, owner) -> str:
        """Each past day's cash drawer, opened in the morning and counted at night: mostly right, sometimes short."""
        from sales.models import CashShift, Payment
        from sales.services import shift_figures

        rnd = random.Random(17)
        tz = timezone.get_current_timezone()
        today = timezone.localdate()
        made = 0
        for loc in Location.objects.filter(is_active=True):
            days = sorted({timezone.localtime(p.order.paid_at, tz).date() for p in Payment.objects.filter(
                order__location=loc, order__status="paid", method="cash", shift__isnull=True).select_related("order")
                if p.order.paid_at})
            for day in days:
                if day >= today or CashShift.objects.filter(location=loc, created_at__date=day).exists():
                    continue
                start = _at(day, 0)
                shift = CashShift.objects.create(location=loc, opened_by=owner, opening_float_paise=200000,
                                                 status="closed", closed_by=owner, closed_at=_at(day, 22, 40))
                Payment.objects.filter(order__location=loc, order__paid_at__gte=start,
                                       order__paid_at__lt=start + timedelta(days=1), shift__isnull=True).update(shift=shift)
                Order.objects.filter(location=loc, paid_at__gte=start, paid_at__lt=start + timedelta(days=1),
                                     shift__isnull=True).update(shift=shift)
                expected = shift_figures(shift)["expected_paise"]
                roll = rnd.random()
                diff = 0 if roll < 0.8 else -rnd.choice([2000, 5000, 10000]) if roll < 0.95 else rnd.choice([1000, 2000])
                CashShift.objects.filter(id=shift.id).update(created_at=_at(day, 7, 30), expected_paise=expected,
                                                            counted_paise=expected + diff)
                made += 1
        return f"drawers: {made} days counted" if made else ""

    def _ads(self, template) -> str:
        """Our own promotion plus partner brands on the customer screen and bills, with two weeks of views."""
        from ads.models import Ad, AdStat

        if Ad.objects.exists():
            return ""
        cafe = template == "cafe"
        today = timezone.localdate()
        rows = [
            dict(kind="own", title="Earn points on every bill", body="Give your number at the counter and every "
                 "₹100 earns points for your next coffee." if cafe else "Give your number and every visit earns points.",
                 cta="Ask at the counter", slots=["customer_screen", "receipt", "ebill"], category="food" if cafe else "beauty"),
            dict(kind="partner", advertiser="FitHub Gym, Indiranagar", title="First week free",
                 body="Show this bill at FitHub for a free week of classes.", code="MISTFIT7", cta="Show this bill",
                 slots=["receipt", "ebill"], category="fitness", pay="per_1000_views", rate_paise=25000,
                 starts_on=today - timedelta(days=14)),
            dict(kind="partner", advertiser="Kaveri Organics", title="Farm vegetables at your door",
                 body="Fresh from Ramanagara farms, delivered by 8 am. 10% off your first box.", code="KAVERI10",
                 cta="Order on WhatsApp", slots=["customer_screen"], category="food", pay="per_month", rate_paise=200000,
                 starts_on=today - timedelta(days=14)),
            dict(kind="partner", advertiser="BrightPath Tuitions", title="Maths and science, Classes 6 to 10",
                 body="Free demo class this Saturday.", cta="Call to book", slots=["receipt"], category="education",
                 status="pending", pay="per_month", rate_paise=150000),
        ]
        made = []
        for r in rows:
            made.append(Ad.objects.create(**{"status": "live", **r}))
        rnd = random.Random(5)
        for back in range(14, -1, -1):
            day = today - timedelta(days=back)
            for ad in made:
                if ad.status != "live":
                    continue
                for slot in ad.slots:
                    views = {"customer_screen": rnd.randint(140, 260), "receipt": rnd.randint(25, 45),
                             "ebill": rnd.randint(3, 12)}[slot]
                    AdStat.objects.create(tenant_id=ad.tenant_id, ad=ad, day=day, slot=slot, views=views)
        return f"ads: {len(made)} ({sum(1 for a in made if a.kind == 'partner')} partners)"

    def _ca_data(self, template) -> str:
        """What an accountant needs to see: suppliers' GSTINs, the service code on the menu, a few company bills."""
        from catalog.models import Item
        from core.validators import gstin_check_char
        from inventory.models import Supplier

        def gstin(stem):
            return stem + gstin_check_char(stem)

        stems = ["29AABCM1234D1Z", "29AAFCN5678K1Z", "29AAGFS4321L1Z", "29AAHCK8765M1Z", "29AAJPR2468Q1Z"]
        n = 0
        for stem, sup in zip(stems, Supplier.objects.filter(gstin="").order_by("name"), strict=False):
            sup.gstin = gstin(stem)
            sup.save(update_fields=["gstin", "updated_at"])
            n += 1
        sac = "996331" if template == "cafe" else "999721"  # restaurant service / beauty treatment
        Item.objects.filter(hsn_code="").update(hsn_code=sac)
        companies = [("Bluepine Software Pvt Ltd", "29AACCB4321E1Z"), ("Kaveri Events LLP", "29AAKFK9876G1Z")]
        made = 0
        if not Order.objects.filter(status="paid").exclude(buyer_gstin="").exists():
            big = list(Order.objects.filter(status="paid", total_paise__gte=60000).order_by("-paid_at")[:6])
            for i, o in enumerate(big):
                name, stem = companies[i % 2]
                Order.objects.filter(id=o.id).update(buyer_gstin=gstin(stem), customer_name=name)
                made += 1
        return f"ca data: {n} supplier GSTINs, {made} company bills"

    def _covers(self) -> str:
        """How many people each past bill was for (the counter asks at billing)."""
        rnd = random.Random(7)
        todo = list(Order.objects.filter(status="paid", covers__isnull=True).annotate(n=Count("lines"))
                    .values_list("id", "n"))
        for oid, n in todo:
            Order.objects.filter(id=oid).update(covers=max(1, min(6, n // 2 + rnd.choice([0, 1, 1, 2]))))
        return f"guest counts on {len(todo)} bills" if todo else ""

    def _staff(self):
        return list(Membership.objects.filter(status=Membership.Status.ACTIVE)
                    .exclude(role__key__in=["owner", "accountant", "viewer"]).select_related("user", "role")
                    .order_by("created_at"))

    def _attendance(self, location, owner) -> str:
        """Seven weeks of shifts and clock-ins before today: mostly on time, some late, one leave, one absence."""
        today = timezone.localdate()
        start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)  # the first of last month
        staff = self._staff()
        ClockEvent.objects.filter(at__lt=_at(today, 0)).delete()
        Shift.objects.filter(day__lt=today, day__gte=start).delete()
        LeaveRequest.objects.filter(reason__startswith="[demo]").delete()
        leave_type = LeaveType.objects.filter(paid=True).first()
        events = 0
        for i, m in enumerate(staff):
            hour = 8 + (i % 3)  # 8, 9 or 10 am starts
            leave_days = set()
            if leave_type and i == 1:  # one person took two days of paid leave last month
                lv_start = start + timedelta(days=17)
                LeaveRequest.objects.create(membership=m, leave_type=leave_type, start_date=lv_start,
                                            end_date=lv_start + timedelta(days=1), reason="[demo] Family function",
                                            status=LeaveRequest.Status.APPROVED, decided_by=owner,
                                            decided_at=_at(lv_start - timedelta(days=5), 18))
                leave_days = {lv_start, lv_start + timedelta(days=1)}
            d = start
            while d < today:
                weekly_off = d.weekday() == (6 if i % 2 == 0 else 0)  # Sunday or Monday off
                if not weekly_off:
                    Shift.objects.create(membership=m, location=location, day=d, start=time(hour, 0),
                                         end=time(hour + 8, 0))
                    roll = random.random()
                    if d not in leave_days and roll > 0.03:  # 3% absent without notice
                        late = random.choice([18, 25, 35, 42]) if roll > 0.88 else random.randint(-6, 6)
                        cin = _at(d, hour) + timedelta(minutes=late)
                        cout = _at(d, hour + 8) + timedelta(minutes=random.randint(-10, 25))
                        ClockEvent.objects.create(membership=m, location=location, kind=ClockEvent.Kind.IN, at=cin,
                                                  source=ClockEvent.Source.COUNTER)
                        ClockEvent.objects.create(membership=m, location=location, kind=ClockEvent.Kind.OUT, at=cout,
                                                  source=ClockEvent.Source.COUNTER)
                        events += 2
                d += timedelta(days=1)
        return f"{events} clock events"

    def _pay(self, owner, perms) -> str:
        """Pay set for everyone; last month's salaries paid into Expenses. This month waits for the owner."""
        from people.payroll import pay_salaries

        rec = RecurringExpense.objects.filter(name="Staff salaries").first()
        if rec:  # salaries now come from attendance, not a fixed monthly bill
            Expense.objects.filter(recurring=rec).delete()
            rec.delete()
        Expense.objects.filter(source=Expense.Source.PAYROLL).delete()
        for m in self._staff():
            basis, amount = PAY.get(m.role.key, ("monthly", 1_500_000))
            PayProfile.objects.update_or_create(membership=m, defaults={"basis": basis, "amount_paise": amount,
                                                                       "working_days": 26})
        today = timezone.localdate()
        last = today.replace(day=1) - timedelta(days=1)
        paid = pay_salaries(last.year, last.month, None, owner, perms)
        return f"salaries paid for {last:%B} (₹{sum(r['earned_paise'] for r in paid) / 100:,.0f})"

    def _purchase_expenses(self, owner) -> str:
        """Stock purchases appear in Expenses; the hand-typed supplies rows from the money seed go."""
        from inventory.services import _purchase_expense

        Expense.objects.filter(source=Expense.Source.MANUAL, vendor__in=SUPPLY_VENDORS,
                               category__main__in=["supplies", "packaging"]).delete()
        Expense.objects.filter(source=Expense.Source.PURCHASE).delete()
        n = 0
        for p in Purchase.objects.filter(status=Purchase.Status.POSTED).select_related("supplier"):
            _purchase_expense(p, owner)
            n += 1
        return f"{n} purchases in Expenses"

    def _loyalty(self) -> str:
        Entry.objects.all().delete()
        program = Program.objects.first() or Program()
        program.is_active, program.points_per_100, program.point_value_paise = True, Decimal(5), 50
        program.min_redeem_points, program.max_redeem_pct, program.welcome_points = 100, 50, 20
        program.birthday_points = 50
        program.save()
        welcomed, rows = set(), []
        orders = Order.objects.filter(status="paid", customer__isnull=False).order_by("paid_at")
        for o in orders:
            if o.customer_id not in welcomed:
                welcomed.add(o.customer_id)
                rows.append((Entry(tenant_id=o.tenant_id, customer_id=o.customer_id, kind="welcome", points=20, order=o,
                                   note="Welcome points"),
                             o.paid_at))
            pts = int(o.taxable_paise * 5 // 10000)
            if pts > 0:
                rows.append((Entry(tenant_id=o.tenant_id, customer_id=o.customer_id, kind="earn", points=pts, order=o,
                                   note=f"Bill {o.bill_number}"), o.paid_at))
        made = Entry.objects.bulk_create([e for e, _ in rows])
        for e, (_, at) in zip(made, rows, strict=True):
            Entry.objects.filter(id=e.id).update(created_at=at, updated_at=at)
        # Some regulars used their points.
        balances = {r["customer_id"]: r["p"] for r in Entry.objects.values("customer_id").annotate(p=Sum("points"))}
        used = 0
        for cid, bal in sorted(balances.items(), key=lambda kv: -kv[1])[:12]:
            last = orders.filter(customer_id=cid).last()
            if bal >= 200 and last:
                e = Entry.objects.create(customer_id=cid, kind="redeem", points=-100, order=last,
                                         note=f"Bill {last.bill_number}")
                Entry.objects.filter(id=e.id).update(created_at=last.paid_at)
                used += 1
        return f"loyalty: {len(welcomed)} members, {used} redemptions"

    def _marketing(self, template, owner, location) -> str:
        Expense.objects.filter(source__in=[Expense.Source.CAMPAIGN, Expense.Source.INFLUENCER]).delete()
        Order.objects.filter(offer__isnull=False, discount_paise=0).update(offer=None)  # links this seed made before
        CampaignRecipient.objects.all().delete()
        Campaign.objects.all().delete()
        Influencer.objects.all().delete()
        Post.objects.all().delete()
        Offer.objects.filter(code__in=["COMEBACK10", "WEEKEND15", "BLRFOODIE", "GLOWUP20"]).delete()
        today = timezone.localdate()
        cafe = template == "cafe"
        back = Offer.objects.create(code="COMEBACK10", name="10% off to come back", kind="percent", value=10,
                                    valid_until=today + timedelta(days=10))
        weekend = Offer.objects.create(code="WEEKEND15" if cafe else "GLOWUP20",
                                       name="Weekend treat" if cafe else "Glow-up weekend", kind="percent",
                                       value=15 if cafe else 20, valid_until=today + timedelta(days=3))
        creator_code = Offer.objects.create(code="BLRFOODIE", name="Creator code", kind="percent", value=15)
        people = list(Customer.objects.filter(marketing_opt_in=True).order_by("-spend_paise"))
        made = []
        for offer, name, days_ago, crowd, message in [
            (back, "Come back for coffee" if cafe else "We miss you", 12, people[len(people) // 2:],
             "Hi {name}, it's been a while. Your favourite is waiting: 10% off with COMEBACK10 till Sunday. – "
             + Tenant.objects.get(id=owner.tenant_id).name),
            (weekend, "Weekend special" if cafe else "Glow-up weekend", 5, people[: len(people) // 2],
             "Hi {name}, this weekend only: " + ("15% off any breakfast" if cafe else "20% off facials")
             + f" with {weekend.code}. See you soon. – " + Tenant.objects.get(id=owner.tenant_id).name),
        ]:
            sent_at = _at(today - timedelta(days=days_ago), 11)
            c = Campaign.objects.create(name=name, message=message, offer=offer, status=Campaign.Status.SENT,
                                        audience_size=len(crowd), sent_count=len(crowd), sent_at=sent_at, created_by=owner)
            CampaignRecipient.objects.bulk_create([CampaignRecipient(tenant_id=c.tenant_id, campaign=c, customer=p,
                                                                     phone=p.phone, status="sent", sent_at=sent_at)
                                                   for p in crowd])
            # Some of them came back after the message and used the code.
            back_orders = list(Order.objects.filter(status="paid", customer__in=crowd, paid_at__gte=sent_at,
                                                    offer__isnull=True).order_by("paid_at"))
            for o in back_orders[: max(3, len(crowd) // 3)]:
                o.offer = offer
                o.save(update_fields=["offer", "updated_at"])
            offer.uses = Order.objects.filter(offer=offer).count()
            offer.save(update_fields=["uses"])
            cost = len(crowd) * 88  # ₹0.88 a WhatsApp marketing message
            self._expense(location, owner, "marketing", cost, "WhatsApp (MSG91)", f"Campaign: {name} ({len(crowd)} messages)",
                          sent_at.date(), Expense.Source.CAMPAIGN, str(c.id))
            made.append(name)
        posted = today - timedelta(days=9)
        collab = Influencer.objects.create(
            name="Bengaluru Food Trails" if cafe else "Glow with Ritu", handle="@blrfoodtrails" if cafe else "@glowwithritu",
            followers=48_000 if cafe else 31_000, fee_paise=500_000 if cafe else 750_000, offer=creator_code,
            status=Influencer.Status.POSTED, posted_on=posted,
            note="Reel on the breakfast menu" if cafe else "Facial review reel")
        walk_ins = list(Order.objects.filter(status="paid", paid_at__gte=_at(posted, 0), offer__isnull=True)
                        .order_by("?")[:9])
        for o in walk_ins:
            o.offer = creator_code
            o.save(update_fields=["offer", "updated_at"])
        self._expense(location, owner, "marketing", collab.fee_paise, collab.name,
                      f"Influencer: {collab.handle} on Instagram", posted, Expense.Source.INFLUENCER, str(collab.id))
        self._post(cafe, owner)
        return f"marketing: {len(made)} campaigns, 1 creator, 1 post"

    def _post(self, cafe: bool, owner) -> None:
        src = Path(settings.BASE_DIR) / "core" / "management" / "commands" / "demo_assets" / "filter-coffee.png"
        url = ""
        if cafe and src.exists():
            dest_dir = Path(settings.MEDIA_ROOT) / "marketing" / "demo"
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest_dir / "filter-coffee.png")
            url = f"{settings.MEDIA_URL}marketing/demo/filter-coffee.png"
        Post.objects.create(
            caption=("Monday mornings deserve real filter coffee. Brewed fresh, served in a steel tumbler, the way "
                     "it should be." if cafe else "Your skin deserves a weekend off too. Book a glow-up facial."),
            hashtags=(["filtercoffee", "bengalurucafe", "indiranagar", "southindianbreakfast", "coffeelovers"]
                      if cafe else ["facial", "bengalurusalon", "selfcare", "glowup"]),
            image_url=url, image_prompt="Filter coffee in a steel tumbler on a wooden table, warm morning light",
            status=Post.Status.POSTED, posted_at=timezone.now() - timedelta(days=3), created_by=owner)

    @staticmethod
    def _expense(location, owner, main, amount, vendor, note, day, source, ref) -> None:
        from money.models import ExpenseCategory

        category = ExpenseCategory.objects.filter(main=main, is_active=True).first()
        if category is None or amount <= 0:
            return
        Expense.objects.create(location=location, category=category, spent_on=day, amount_paise=amount,
                               vendor=vendor[:120], paid_by=Expense.PaidBy.UPI, status=Expense.Status.APPROVED,
                               note=note[:300], created_by=owner, decided_by=owner, decided_at=timezone.now(),
                               source=source, source_ref=ref)

    def _cameras(self, template, location, owner) -> str:
        Check.objects.all().delete()
        Camera.objects.all().delete()
        now = timezone.now()
        if template == "cafe":
            cams = [("Dining area", "tables", "", [
                ("Lunch rush: 6 of 8 tables busy. Table 3 has plates left and no guests.", 14, 0,
                 [{"name": "Table 3", "state": "needs_cleaning"}],
                 [], ["Table 3: needs cleaning (seen on Dining area)"]),
                ("Quiet afternoon: 2 tables in use, the rest clean.", 4, 0, [], [], []),
            ]), ("Kitchen", "kitchen", "Cooks wear caps; food stays covered", [
                ("Two cooks at the stove, counters clean.", 2, 0, [], [], []),
                ("One cook without a cap near the dosa tawa.", 3, 0, [],
                 [{"kind": "hygiene", "severity": "medium", "detail": "One cook without a cap near the dosa tawa"}], []),
            ]), ("Counter", "counter", "", [
                ("Queue of 6 at the billing counter, one person billing.", 9, 6, [],
                 [{"kind": "queue", "severity": "medium", "detail": "6 people waiting to pay; open a second counter"}], []),
                ("Counter clear, cashier present.", 2, 0, [], [], []),
            ])]
        else:
            cams = [("Styling floor", "chairs", "Towels go to the bin after each client", [
                ("3 of 4 chairs in use; station 2 has hair on the floor.", 6, 0, [], [
                    {"kind": "cleanliness", "severity": "low", "detail": "Hair on the floor around station 2"}], []),
                ("All stations clean, 1 client waiting at reception.", 3, 1, [], [], []),
            ])]
        n = 0
        for name, area, rules, checks in cams:
            cam = Camera.objects.create(location=location, name=name, area=area, rules=rules, check_every_sec=300,
                                        last_checked_at=now - timedelta(minutes=8))
            for k, (summary, people, queue, tables, issues, actions) in enumerate(checks):
                # The second check of each camera is the latest (about 8 minutes ago); the first is from lunch.
                at = now - timedelta(minutes=8) if k == len(checks) - 1 else now.replace(hour=7, minute=40)
                if at > now:
                    at = now - timedelta(hours=1)
                c = Check.objects.create(camera=cam, summary=summary, people=people, queue=queue, tables=tables,
                                         issues=issues, actions=actions, by=owner)
                Check.objects.filter(id=c.id).update(created_at=at)
                n += 1
        return f"{len(cams)} cameras, {n} checks"

    def _google(self, location) -> str:
        GooglePlace.objects.filter(location=location).delete()
        today = timezone.localdate()
        ages = [2, 4, 7, 14, 21]
        GooglePlace.objects.create(
            location=location, place_id="demo-morning-mist", name="Morning Mist Café",
            maps_url="https://maps.google.com/", rating=Decimal("4.4"), rating_count=312,
            previous_rating=Decimal("4.3"), previous_count=298, fetched_at=timezone.now(),
            hours=["Monday–Sunday: 7:00 AM – 10:00 PM"],
            reviews=[{"rating": r, "when": when, "author": who, "text": text,
                      "published_at": _at(today - timedelta(days=age), 10).isoformat()}
                     for (r, when, who, text), age in zip(REVIEWS, ages, strict=True)])
        return "Google listing (sample)"
