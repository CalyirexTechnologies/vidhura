"""Udhaar limits, write-offs and how long it's owed; bringing a whole menu in from CSV or an AI-read photo."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_udhaar_limit_write_off_and_how_long_it_is_owed(shop, api):  # noqa: F811
    owner, cashier, manager = (api(shop[k], shop["tenant"]) for k in ("owner", "cashier", "manager"))
    udhaar = [{"method": "udhaar", "amount_paise": 11000}]
    first = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678", customer_name="Ravi",
                 payments=udhaar).json()
    customer_id = first["order"]["customer"]
    owner.patch(f"/api/customers/{customer_id}/", {"credit_limit_paise": 15000}, format="json")
    over = bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678", payments=udhaar)
    assert over.status_code == 400 and "over their ₹150 limit" in str(over.json())
    assert bill(manager, shop, [line(shop, "Masala dosa")], customer_phone="98123 45678",
                payments=udhaar).status_code == 201  # a manager may allow it
    with tenant_context(shop["tenant"].id):
        from customers.models import KhataEntry

        KhataEntry.objects.filter(kind="bill").order_by("created_at").update(
            created_at=timezone.now() - timedelta(days=40))
    status = owner.get(f"/api/customers/{customer_id}/").json()["udhaar"]
    assert status["balance_paise"] == 22000 and status["over_limit"] is True and status["days_owed"] >= 40
    assert cashier.post(f"/api/customers/{customer_id}/write-off/", {"amount_paise": 1000, "reason": "x"},
                        format="json").status_code == 403
    r = owner.post(f"/api/customers/{customer_id}/write-off/", {"amount_paise": 2000, "reason": "Moved away"},
                   format="json")
    assert r.status_code == 200 and r.json()["udhaar_paise"] == 20000


def test_a_menu_comes_in_from_csv_with_sizes_and_updates(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    csv = ("Item Name,Section,Rate,Size,GST %\n"
           "Masala dosa,Food,120,,5\n"
           "Mango lassi,Drinks,90,Regular,5\n"
           "Mango lassi,Drinks,130,Large,5\n"
           "Mystery,Drinks,,,\n"
           "Gold leaf shake,Drinks,900,,7\n")
    assert cashier.post("/api/catalog/import/", {"csv": csv}, format="json").status_code == 403
    preview = owner.post("/api/catalog/import/", {"csv": csv}, format="json").json()
    by_row = {r["row"]: r for r in preview["rows"]}
    assert preview["ready"] == 3 and preview["with_errors"] == 2
    assert by_row[1]["action"] == "update" and by_row[2]["action"] == "create"
    assert by_row[4]["errors"] == ["No price."] and "isn't a GST rate" in by_row[5]["errors"][0]
    saved = owner.post("/api/catalog/import/", {"csv": csv, "dry_run": False}, format="json")
    assert saved.status_code == 201 and saved.json()["created"] == 1 and saved.json()["updated"] == 1
    assert saved.json()["categories_created"] == 1 and saved.json()["skipped"] == 2
    with tenant_context(shop["tenant"].id):
        from catalog.models import Item

        lassi = Item.objects.get(name="Mango lassi")
        assert sorted(v.price_paise for v in lassi.variants.all()) == [9000, 13000] and lassi.category.name == "Drinks"
        assert Item.objects.get(name="Masala dosa").price_paise == 12000


def test_the_ai_reads_a_menu_photo_into_rows(shop, api, model):  # noqa: F811
    script, calls = model
    owner = api(shop["owner"], shop["tenant"])
    script.append(reply([Block(type="tool_use", id="t1", name="menu_rows", input={"items": [
        {"name": "Ghee roast dosa", "category": "Dosas", "price_rupees": 140},
        {"name": "Filter coffee", "category": "Beverages", "price_rupees": 45, "size": "Small"}]})], "tool_use"))
    photo = SimpleUploadedFile("menu.jpg", b"\xff\xd8\xff\xe0fakejpeg", content_type="image/jpeg")
    rows = owner.post("/api/catalog/import/read/", {"file": photo}, format="multipart").json()["rows"]
    assert rows[0]["name"] == "Ghee roast dosa" and rows[1]["size"] == "Small"
    assert calls[0]["messages"][0]["content"][0]["type"] == "image"
    preview = owner.post("/api/catalog/import/", {"rows": rows}, format="json").json()
    assert preview["ready"] == 2 and preview["rows"][0]["price_paise"] == 14000
