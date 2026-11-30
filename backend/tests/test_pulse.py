"""The hourly store pulse by email: figures from the records against the same time yesterday, sent on the hour during
business hours only, once per hour slot, and never when it is off. Emails go to Django's in-memory outbox."""

from datetime import datetime, timedelta

import pytest
from django.core import mail
from django.utils import timezone

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def gmail(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "cafe@example.com", "app-password"


def _settings(tenant, **kw):
    with tenant_context(tenant.id):
        from home.eod import settings_row

        s = settings_row()
        # Only the pulse here: the WhatsApp report and the end-of-day email are off so they can't add mail.
        for k, v in {"email": "owner@example.com", "is_active": False, "email_active": False, "pulse_active": True,
                     "pulse_start": 9, "pulse_end": 22, **kw}.items():
            setattr(s, k, v)
        s.save()
        return s


def _at(hh, mm, days=0):
    tz = timezone.get_current_timezone()
    day = timezone.localdate() + timedelta(days=days)
    return timezone.make_aware(datetime(day.year, day.month, day.day, hh, mm), tz)


def test_pulse_figures_match_the_records_and_compare_with_the_same_time_yesterday(shop, api, gmail):  # noqa: F811
    from django.db.models import Sum

    cashier = api(shop["cashier"], shop["tenant"])
    a = bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}])
    b = bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}])
    c = bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "cash", "amount_paise": 11000}])
    d = bill(cashier, shop, [line(shop, "Veg puff")], payments=[{"method": "upi", "amount_paise": 4500}])
    held = bill(cashier, shop, [line(shop, "Filter coffee", 2)], hold=True).json()["order"]
    with tenant_context(shop["tenant"].id):
        from home import pulse
        from sales.models import Order, Payment

        ids = {k: r.json()["order"]["id"] for k, r in {"a": a, "b": b, "c": c, "d": d}.items()}
        Order.objects.filter(id__in=[ids["a"], ids["b"]]).update(paid_at=_at(10, 0))  # today, before 15:00
        Order.objects.filter(id=ids["c"]).update(paid_at=_at(10, 30, days=-1))  # yesterday, before 15:00: counted
        Order.objects.filter(id=ids["d"]).update(paid_at=_at(16, 0, days=-1))  # yesterday, after 15:00: not counted
        Order.objects.filter(id=held["id"]).update(created_at=_at(14, 0))
        r = pulse.build(_at(15, 0))

        today = Order.objects.filter(id__in=[ids["a"], ids["b"]])
        assert r["sales"]["sales_paise"] == today.aggregate(s=Sum("total_paise"))["s"] == 26000
        assert r["sales"]["bills"] == 2 and r["sales"]["average_bill_paise"] == 13000
        assert r["yesterday"]["sales_paise"] == 11000 and r["yesterday"]["bills"] == 1
        assert r["change"] == {"sales_pct": 136, "bills": 1, "average_pct": 18}
        assert r["last_hour"]["bills"] == 0  # nothing paid between 14:00 and 15:00
        assert r["top_items"][0] == {"name": "Masala dosa", "qty": 2.0, "sales_paise": 22000}
        assert {p["method"]: p["amount_paise"] for p in r["payments"]["methods"]} == {
            m: Payment.objects.filter(order__in=today, method=m).aggregate(s=Sum("amount_paise"))["s"]
            for m in ("upi", "cash")} == {"upi": 22000, "cash": 4000}
        assert r["open_bills"]["count"] == 1 and r["open_bills"]["total_paise"] == 8000
        assert r["open_bills"]["oldest_minutes"] == 60
        assert r["headline"] == "₹260 from 2 bills" and r["note"]

        with timezone.override(timezone.get_current_timezone()):
            subject, text, html = pulse.render(r, "Chai Point")
    assert "₹260 from 2 bills" in subject and "up 136% on yesterday" in subject
    assert "Sales so far today: ₹260" in text and "Masala dosa" in text
    assert "#e32e12" in html and "₹260" in html and "border-left" not in html and "<style" not in html
    assert "green" not in html.lower()


def test_pulse_goes_on_the_hour_in_business_hours_once_per_slot(shop, api, gmail):  # noqa: F811
    from home.digest import run_for_business

    _settings(shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from home import pulse
        from home.models import ReportDelivery

        assert pulse.run(_at(8, 5)) == []  # before opening
        assert run_for_business(_at(9, 2)) == ["hourly pulse 09:00: sent"]
        assert pulse.run(_at(9, 12)) == [] and pulse.run(_at(9, 19)) == []  # the 9 o'clock slot is taken
        assert pulse.run(_at(9, 40)) == []  # not on the hour
        assert pulse.run(_at(10, 0)) == ["hourly pulse 10:00: sent"]
        assert pulse.run(_at(22, 5)) == ["hourly pulse 22:00: sent"]  # the last hour is included
        assert pulse.run(_at(23, 0)) == [] and pulse.run(_at(2, 0, days=1)) == []  # closed
        sent = ReportDelivery.objects.filter(channel="pulse").order_by("slot")
        assert [(d.slot, d.status, d.trigger, d.to) for d in sent] == [
            ("09:00", "sent", "schedule", "owner@example.com"), ("10:00", "sent", "schedule", "owner@example.com"),
            ("22:00", "sent", "schedule", "owner@example.com")]
        # Sending this hour's pulse by hand claims the slot, so the scheduler doesn't send it again.
        assert pulse.send_this_hour(_at(12, 40)).status == "sent"
        assert pulse.send_this_hour(_at(12, 50)) is None and pulse.run(_at(12, 5)) == []
        # Two schedulers at once still send one pulse.
        day = _at(13, 0).date()
        assert pulse.claim("pulse", day, "13:00", "owner@example.com") is not None
        assert pulse.claim("pulse", day, "13:00", "owner@example.com") is None
    assert len(mail.outbox) == 4
    msg = mail.outbox[0]
    assert msg.to == ["owner@example.com"] and msg.subject.startswith("Chai Point at 9:02 am")
    assert msg.alternatives and msg.alternatives[0][1] == "text/html" and "Store pulse" in msg.alternatives[0][0]


def test_pulse_hours_follow_the_settings(shop, gmail):  # noqa: F811
    _settings(shop["tenant"], pulse_start=11, pulse_end=13)
    with tenant_context(shop["tenant"].id):
        from home import pulse

        assert pulse.run(_at(10, 1)) == [] and pulse.run(_at(14, 1)) == []
        assert pulse.run(_at(11, 1)) and pulse.run(_at(13, 1))
    assert len(mail.outbox) == 2


def test_no_pulse_when_it_is_off_or_there_is_no_address(shop, gmail):  # noqa: F811
    from home.digest import run_for_business

    _settings(shop["tenant"], pulse_active=False)
    with tenant_context(shop["tenant"].id):
        from home import pulse
        from home.models import DigestSettings, ReportDelivery

        assert DigestSettings._meta.get_field("pulse_active").default is False  # off unless the owner turns it on
        assert run_for_business(_at(10, 1)) == [] and pulse.run(_at(11, 1)) == []
        DigestSettings.objects.update(pulse_active=True, email="")
        assert pulse.run(_at(12, 1)) == [] and pulse.send_this_hour(_at(12, 30)) is None
        assert not ReportDelivery.objects.filter(channel="pulse").exists()
    assert len(mail.outbox) == 0


def test_a_failed_pulse_is_retried_within_its_hour_then_dropped(shop, gmail, monkeypatch):  # noqa: F811
    from messaging import email

    _settings(shop["tenant"])

    def broken(*a, **kw):
        raise email.EmailFailed("SMTP down")

    monkeypatch.setattr(email, "send", broken)
    with tenant_context(shop["tenant"].id):
        from home import pulse
        from home.models import ReportDelivery

        assert pulse.run(_at(10, 1)) == ["hourly pulse 10:00: retry"]
        d = ReportDelivery.objects.get(channel="pulse")
        assert d.attempts == 1 and d.next_attempt_at == _at(10, 6) and "SMTP down" in d.error
        monkeypatch.undo()
        ReportDelivery.objects.filter(id=d.id).update(created_at=_at(10, 1))
        assert pulse.run(_at(10, 7)) == ["hourly pulse 10:00 retry 2: sent"]
        assert len(mail.outbox) == 1
        monkeypatch.setattr(email, "send", broken)
        assert pulse.run(_at(11, 2)) == ["hourly pulse 11:00: retry"]
        late = ReportDelivery.objects.get(channel="pulse", slot="11:00")
        ReportDelivery.objects.filter(id=late.id).update(created_at=_at(11, 2))
        assert pulse.run(_at(12, 0) + timedelta(seconds=-1)) == []  # 58 minutes on: the next pulse replaces it
        late.refresh_from_db()
        assert late.status == "failed" and late.attempts == 1


def test_pulse_settings_in_the_daily_report_api(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    got = owner.get("/api/home/digest/settings/").json()
    assert (got["pulse_active"], got["pulse_start"], got["pulse_end"]) == (False, 9, 22)
    body = {"is_active": True, "times": ["21:00"], "pulse_active": True, "pulse_start": 10, "pulse_end": 20}
    saved = owner.put("/api/home/digest/settings/", body, format="json").json()
    assert (saved["pulse_active"], saved["pulse_start"], saved["pulse_end"]) == (True, 10, 20)
    assert owner.put("/api/home/digest/settings/", {**body, "pulse_start": 21}, format="json").status_code == 400
    assert owner.put("/api/home/digest/settings/", {**body, "pulse_end": 24}, format="json").status_code == 400
    assert cashier.put("/api/home/digest/settings/", body, format="json").status_code == 403
    # Leaving the pulse fields out keeps them.
    kept = owner.put("/api/home/digest/settings/", {"is_active": True, "times": []}, format="json").json()
    assert (kept["pulse_active"], kept["pulse_start"], kept["pulse_end"]) == (True, 10, 20)
