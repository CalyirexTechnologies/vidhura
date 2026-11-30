"""Stock extras: part deliveries, expiry with the oldest batch used first, and the supplier's delivery days."""

from datetime import datetime, time, timedelta

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_a_part_delivery_leaves_the_rest_due_and_expiry_uses_the_oldest_first(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    sup = owner.post("/api/inventory/suppliers/", {"name": "Nandini", "lead_days": 1}, format="json").json()
    milk = owner.post("/api/inventory/items/", {"name": "Milk", "unit": "l", "cost_per_unit_paise": 5600,
                                                "supplier": sup["id"], "shelf_life_days": 2}, format="json").json()
    po = owner.post("/api/inventory/orders/", {"supplier": sup["id"], "location": str(shop["location"].id),
                                               "lines": [{"stock_item": milk["id"], "qty": "20"}]}, format="json").json()
    first = owner.post(f"/api/inventory/orders/{po['id']}/receive/", {"lines": [{"stock_item": milk["id"], "qty": "12"}]},
                       format="json").json()
    owner.post(f"/api/inventory/purchases/{first['id']}/post/")
    assert owner.get(f"/api/inventory/orders/{po['id']}/").json()["status"] == "part"
    too_much = owner.post(f"/api/inventory/orders/{po['id']}/receive/",
                          {"lines": [{"stock_item": milk["id"], "qty": "9"}]}, format="json")
    assert too_much.status_code == 400
    rest = owner.post(f"/api/inventory/orders/{po['id']}/receive/").json()  # everything still due: 8 L
    assert rest["lines"][0]["qty"] == 8
    owner.post(f"/api/inventory/purchases/{rest['id']}/post/")
    assert owner.get(f"/api/inventory/orders/{po['id']}/").json()["status"] == "received"

    with tenant_context(shop["tenant"].id):
        from inventory.models import PurchaseLine
        from inventory.services import expiring

        # The first delivery was three days ago and expires tomorrow; the second is fresh.
        PurchaseLine.objects.filter(purchase_id=first["id"]).update(expiry_on=timezone.localdate() + timedelta(days=1))
        from inventory.models import Purchase

        Purchase.objects.filter(id=first["id"]).update(invoice_date=timezone.localdate() - timedelta(days=3))
        soon = expiring(3)
        assert soon[0]["stock_item"] == "Milk" and soon[0]["qty"] == 12 and soon[0]["days_left"] == 1
        from inventory.models import Movement

        Movement.objects.create(location=shop["location"], stock_item_id=milk["id"], kind="wastage", qty=-10,
                                at=timezone.now())
        assert expiring(3)[0]["qty"] == 2  # 10 L are gone; the oldest went first, 2 L of it are left


def test_the_next_delivery_follows_the_suppliers_days_and_cutoff(shop, api):  # noqa: F811
    from inventory.models import Supplier
    from inventory.services import next_delivery

    with tenant_context(shop["tenant"].id):
        s = Supplier.objects.create(name="Metro", lead_days=1, delivery_days=[0, 3], order_cutoff=time(18, 0))
        tz = timezone.get_current_timezone()
        friday_noon = timezone.make_aware(datetime(2026, 11, 20, 12, 0), tz)  # a Friday
        assert next_delivery(s, friday_noon)["date"].weekday() == 0  # next Monday
        wednesday_night = timezone.make_aware(datetime(2026, 11, 18, 20, 0), tz)  # after the cut-off
        assert next_delivery(s, wednesday_night)["date"].isoformat() == "2026-11-23"  # Thursday is missed
