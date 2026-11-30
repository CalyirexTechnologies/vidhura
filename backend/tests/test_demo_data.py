"""The restaurant demo seed (seed_restaurant) and demo day's live mode (demo_live): data grows, tables get bills,
targets exist, running twice adds nothing, and nothing is ever sent."""

import io
import random
from datetime import time, timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from core.context import tenant_context
from core.management import demo_kit as kit
from tests.test_sales import shop  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db(databases=["default", "platform"])


@pytest.fixture
def live_looking(settings, monkeypatch):
    """Settings that WOULD send (linked WhatsApp, MSG91 key and bill template, SMTP login), and a recorder on every
    way out. The demo commands must switch all of it off and never reach any of it."""
    settings.WHATSAPP = {**settings.WHATSAPP, "PROVIDER": "wppconnect", "BRIDGE_URL": "http://127.0.0.1:9"}
    settings.MESSAGING = {**settings.MESSAGING, "MODE": "msg91", "MSG91_AUTH_KEY": "key", "MSG91_WA_NUMBER": "919000000000",
                          "MSG91_WA_BILL_TEMPLATE": "bill"}
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "demo@example.org", "app-password"
    attempts = []
    monkeypatch.setattr(kit, "_refuse", lambda *a, **k: attempts.append(a))
    from sales import services as sales

    monkeypatch.setattr(sales, "send_bill", lambda *a, **k: attempts.append(("send_bill", a)))
    monkeypatch.setattr(sales, "send_bill_email", lambda *a, **k: attempts.append(("send_bill_email", a)))
    return attempts


def _history(shop, days=3, per_day=5):  # noqa: F811
    """A few past counter bills, the way the café's older history looks before the seed sorts it."""
    from access.policy import effective_permissions
    from sales import services as sales
    from sales.models import Order, Payment
    from tenancy.models import Membership
    from tenancy.services import enabled_modules

    rnd = random.Random(3)
    with tenant_context(shop["tenant"].id, shop["owner"].id):
        owner = Membership.objects.select_related("role").get(user=shop["owner"])
        perms = effective_permissions(owner.role.permissions, enabled_modules())
        names = ["Filter coffee", "Masala dosa", "Idli vada", "Cold coffee", "Paneer sandwich", "Masala chai"]
        for back in range(days, 0, -1):
            for n in range(per_day):
                lines = [{"item": str(shop["items"][x].id), "qty": 1} for x in rnd.sample(names, rnd.randint(1, 3))]
                total = sales.price_cart(shop["location"], lines, perms=perms).totals.total_paise
                order = sales.checkout(location=shop["location"], raw_lines=lines, membership=owner, perms=perms,
                                       payments=[{"method": "upi", "amount_paise": total}], covers=rnd.randint(1, 4))
                when = kit.local(timezone.localdate() - timedelta(days=back), 9 + n * 2, rnd.randint(0, 59))
                Order.objects.filter(id=order.id).update(created_at=when, paid_at=when, token=None)
                Payment.objects.filter(order=order).update(created_at=when)


def _counts(tenant_id):
    from catalog.models import Item
    from home.models import Target
    from inventory.models import Movement, Purchase, RecipeLine
    from metering.models import Budget
    from sales.models import KitchenTicket, Order

    with tenant_context(tenant_id):
        return {"orders": Order.objects.count(), "items": Item.objects.filter(is_active=True).count(),
                "recipes": RecipeLine.objects.count(), "targets": Target.objects.count(),
                "budgets": Budget.objects.count(), "purchases": Purchase.objects.count(),
                "movements": Movement.objects.count(), "tickets": KitchenTicket.objects.count(),
                "dine_in": Order.objects.filter(resource__isnull=False).count()}


def test_seed_grows_the_menu_gives_tables_bills_and_runs_twice_safely(shop, live_looking):  # noqa: F811
    _history(shop)
    out = io.StringIO()
    call_command("seed_restaurant", business=str(shop["tenant"].id), days=3, stdout=out)
    first = _counts(shop["tenant"].id)

    from catalog.models import Category, Item
    from home.models import Target
    from sales.models import Order

    with tenant_context(shop["tenant"].id):
        assert first["items"] >= 38  # the 10 starter dishes kept, about 30 added
        assert Category.objects.filter(is_active=True).count() == 8
        assert Item.objects.filter(name="Masala dosa", category__name="South Indian").exists()
        assert Item.objects.get(name="Chicken biryani bowl").cost_paise > 0  # costed from its recipe
        assert first["recipes"] > 100
        table_bills = Order.objects.filter(status="paid", resource__isnull=False)
        assert table_bills.exists()
        assert not table_bills.exclude(mode="dine_in").exists() and not table_bills.filter(covers__isnull=True).exists()
        assert not Order.objects.filter(status="paid", resource__isnull=True, mode="dine_in").exists()
        assert not Order.objects.filter(resource__name__in=["Table 1", "Table 3"], status="open").exists()
        assert {t.kind for t in Target.objects.all()} >= {"daily_sales", "weekly_sales", "monthly_sales"}
        from sales.reports import table_performance

        report = table_performance(timezone.localdate() - timedelta(days=7), timezone.localdate())
        busy = [r for r in report["tables"] if r["bills"]]
        assert busy and all(r["average_bill_paise"] > 0 and r["guests"] > 0 for r in busy)
        assert report["by_mode"]["dine_in"]["bills"] == table_bills.count()
    assert first["budgets"] >= 1

    call_command("seed_restaurant", business=str(shop["tenant"].id), days=3, stdout=io.StringIO())
    assert _counts(shop["tenant"].id) == first  # nothing added the second time
    assert live_looking == []  # nothing tried to send anything


def test_a_demo_bill_with_a_customer_phone_sends_nothing(shop, live_looking):  # noqa: F811
    from messaging.models import EmailMessage
    from metering.models import CostEvent

    with kit.no_messages(), tenant_context(shop["tenant"].id):
        cast = kit.Cast()
        from customers import services as customers

        guest = customers.find_or_create("+919800000123", "Demo Guest", opt_in=True)
        line = {"item": str(shop["items"]["Masala dosa"].id), "qty": 2}
        order = kit.ring_up(cast, member=cast.cashier, lines=[line], mode="takeaway", covers=1, customer=guest,
                            method="cash", rnd=random.Random(1))
        assert order.status == "paid" and order.customer_phone == "+919800000123"
        assert not CostEvent.objects.filter(provider__in=["msg91", "wppconnect", "gmail"]).exists()
        assert not EmailMessage.objects.exists()
    assert live_looking == []
    from django.conf import settings

    assert settings.MESSAGING["MSG91_AUTH_KEY"] == "key"  # put back as it was afterwards


def test_live_tick_seats_orders_settles_and_cleans_but_leaves_kept_and_touched_tables(shop, live_looking):  # noqa: F811
    from audit.models import AuditLog
    from core.management.commands.demo_live import Live
    from resources.models import Resource
    from sales.models import KitchenTicket, Order

    tid = shop["tenant"].id
    call_command("seed_restaurant", business=str(shop["tenant"].id), days=1, stdout=io.StringIO())
    with tenant_context(tid):
        touched = Resource.objects.get(name="Table 2")
        AuditLog.objects.create(action="resource.seated", entity_type="resources.resource", entity_id=str(touched.id),
                                summary="A person seated a party", request_id="req-1")
    with kit.no_messages():
        live = Live(tid, opens=time(0, 0), closes=time(23, 59, 59), rnd=random.Random(5), backfill=False)
        live.rate = lambda now: 0  # no random arrivals: the test decides
        live.start()
        live.tick(arrive="dine")
        assert len(live.parties) == 1
        table_id, party = next(iter(live.parties.items()))
        party["order_after"] = 0
        live.tick()
        with tenant_context(tid):
            order = Order.objects.get(resource_id=table_id, status="open")
            assert order.mode == "dine_in" and order.tickets.exists()
            KitchenTicket.objects.filter(order=order).update(status="served")
        party["dwell"] = 0
        live.tick()
        with tenant_context(tid):
            order.refresh_from_db()
            assert order.status == "paid" and order.resource_id == table_id
            assert Resource.objects.get(id=table_id).status == "needs_cleaning"
        live.cleaning[table_id] = timezone.now() - timedelta(minutes=1)
        live.tick()
        live.cleaning[table_id] = timezone.now() - timedelta(minutes=1)
        live.tick()
        live.tick(arrive="takeaway")
        with tenant_context(tid):
            assert Resource.objects.get(id=table_id).status == "ready"
            takeaway = Order.objects.filter(mode="takeaway", status="paid").order_by("-paid_at").first()
            assert takeaway.tickets.exists() and takeaway.token
            for name in ["Table 1", "Table 3", "Table 2"]:  # kept, kept, touched by a person
                assert table_id != Resource.objects.get(name=name).id
                assert not Order.objects.filter(resource__name=name, created_at__gte=timezone.now() - timedelta(
                    minutes=5)).exists()
    assert live_looking == []
