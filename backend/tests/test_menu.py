"""Menu parity: add-ons, combos, location prices, selling hours, kitchen tickets (KOT) and bulk changes."""

from datetime import time

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401 - the shop fixture

pytestmark = pytest.mark.django_db


def quote(client, shop, lines):  # noqa: F811
    return client.post("/api/sales/quote/", {"location": str(shop["location"].id), "lines": lines}, format="json")


def test_addons_are_priced_and_their_rules_enforced(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    coffee = shop["items"]["Filter coffee"]
    group = owner.post("/api/catalog/addon-groups/", {
        "name": "Milk", "min_select": 1, "max_select": 1, "item_ids": [str(coffee.id)],
        "modifiers": [{"name": "Regular", "price_delta_paise": 0}, {"name": "Oat milk", "price_delta_paise": 3000}],
    }, format="json").json()
    oat = next(m for m in group["modifiers"] if m["name"] == "Oat milk")
    assert quote(owner, shop, [{"item": str(coffee.id)}]).status_code == 400  # milk must be chosen
    q = quote(owner, shop, [{"item": str(coffee.id), "modifiers": [oat["id"]]}]).json()
    assert q["total_paise"] == 7000 and q["lines"][0]["name"] == "Filter coffee + Oat milk"
    r = bill(owner, shop, [{"item": str(coffee.id), "modifiers": [oat["id"]]}],
             payments=[{"method": "upi", "amount_paise": 7000}])
    assert r.json()["order"]["lines"][0]["extras"]["modifiers"][0]["name"] == "Oat milk"


def test_combo_needs_its_choices_and_adds_surcharges(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    combo = owner.post("/api/catalog/items/", {"name": "Breakfast combo", "price_paise": 15000, "tax_bp": 500},
                       format="json").json()
    items = shop["items"]
    r = owner.put(f"/api/catalog/item-extras/{combo['id']}/combo/", {
        "parts": [{"item": str(items["Masala dosa"].id), "qty": 1}],
        "choices": [{"name": "Pick a drink", "choose": 1, "options": [
            {"item": str(items["Filter coffee"].id)}, {"item": str(items["Cold coffee"].id), "surcharge_paise": 4000}]}],
    }, format="json").json()
    assert r["is_combo"] and r["combo"]["choices"][0]["name"] == "Pick a drink"
    choice = r["combo"]["choices"][0]
    cold = next(o for o in choice["options"] if o["item_name"] == "Cold coffee")
    assert quote(owner, shop, [{"item": combo["id"]}]).status_code == 400
    q = quote(owner, shop, [{"item": combo["id"], "choices": [{"choice": choice["id"], "options": [cold["id"]]}]}]).json()
    assert q["total_paise"] == 19000


def test_location_prices_and_selling_hours(shop, api):  # noqa: F811
    from catalog.models import Item

    owner = api(shop["owner"], shop["tenant"])
    puff = shop["items"]["Veg puff"]
    owner.put(f"/api/catalog/item-extras/{puff.id}/location-prices/",
              [{"location": str(shop["location"].id), "price_paise": 5500}], format="json")
    assert quote(owner, shop, [line(shop, "Veg puff")]).json()["total_paise"] == 5500
    with tenant_context(shop["tenant"].id):
        Item.objects.filter(id=puff.id).update(available_from=time(0, 0), available_until=time(0, 1))
    r = quote(owner, shop, [line(shop, "Veg puff")])
    assert r.status_code == 400 and "on sale from" in str(r.json())


def test_kitchen_rounds_with_cancellations_and_the_display(shop, api):  # noqa: F811
    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    held = bill(cashier, shop, [line(shop, "Masala dosa", 2)], hold=True).json()["order"]
    first = owner.post(f"/api/orders/{held['id']}/send-to-kitchen/").json()
    assert first["number"] == 1 and first["lines"][0]["qty"] == 2
    assert owner.post(f"/api/orders/{held['id']}/send-to-kitchen/").status_code == 400  # nothing new
    bill(cashier, shop, [line(shop, "Masala dosa", 1), line(shop, "Filter coffee")], hold=True, order=held["id"],
         cancellations=[{"item": str(shop["items"]["Masala dosa"].id), "reason": "changed_mind"}])
    second = owner.post(f"/api/orders/{held['id']}/send-to-kitchen/").json()
    rows = {r["name"]: r["qty"] for r in second["lines"]}
    assert second["number"] == 2 and rows == {"Masala dosa": -1, "Filter coffee": 1}
    board = owner.get("/api/kitchen/tickets/").json()
    assert [t["number"] for t in board] == [1, 2]
    assert owner.post(f"/api/kitchen/tickets/{first['id']}/advance/").json()["status"] == "preparing"


def test_bulk_price_rise_is_recorded(shop, api):  # noqa: F811
    from catalog.models import PriceChange

    owner = api(shop["owner"], shop["tenant"])
    ids = [str(shop["items"][n].id) for n in ("Masala dosa", "Idli vada")]
    out = owner.post("/api/catalog/item-extras/bulk/", {"item_ids": ids, "op": "price_pct", "value": "10"},
                     format="json").json()
    assert sorted(i["price_paise"] for i in out) == [8800, 12100]
    with tenant_context(shop["tenant"].id):
        assert PriceChange.objects.filter(field="price").count() == 2
