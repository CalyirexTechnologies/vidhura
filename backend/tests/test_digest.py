"""The end-of-day report and the night jobs."""

from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_the_daily_report_has_the_days_numbers_and_sends_in_dev(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}])
    report = owner.get("/api/home/digest/").json()
    assert report["bills"] == 1 and "₹220 from 1 bills" in report["text"]
    sent = owner.post("/api/home/digest/").json()
    assert sent["sent"] is True and sent["channel"] == "dev"
    assert owner.put("/api/home/digest/settings/", {"is_active": True, "times": ["21:00", "16:00"]},
                     format="json").json()["times"] == ["16:00", "21:00"]
    assert cashier.put("/api/home/digest/settings/", {"is_active": False, "times": []}, format="json").status_code == 403


def test_the_night_closes_yesterdays_open_drawer_and_reports_go_out_on_time(shop, api):  # noqa: F811
    from home.digest import due_now

    owner = api(shop["owner"], shop["tenant"])
    owner.post("/api/drawer/open/", {"location": str(shop["location"].id), "opening_float_paise": 50000}, format="json")
    with tenant_context(shop["tenant"].id):
        from sales.models import CashShift

        CashShift.objects.update(created_at=timezone.now() - timedelta(days=1))
    from home.digest import run_for_business

    with tenant_context(shop["tenant"].id):
        assert "closed 1 drawer(s)" in run_for_business(timezone.localtime().replace(hour=4))
        s = CashShift.objects.get()
        assert s.status == "closed" and "automatically" in s.note and s.expected_paise == 50000
    tz = timezone.get_current_timezone()
    assert due_now(["20:00"], timezone.make_aware(datetime(2026, 11, 21, 20, 4), tz))
    assert not due_now(["20:00"], timezone.make_aware(datetime(2026, 11, 21, 20, 30), tz))
