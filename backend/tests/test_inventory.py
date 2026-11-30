"""Stock: recipes take stock out on each sale, purchases put it back in and move costs, reorders, suppliers, counts."""

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def stock(client, name, unit="l", **kw):
    r = client.post("/api/inventory/items/", {"name": name, "unit": unit, **kw}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def level(client, name):
    return next(r for r in client.get("/api/inventory/items/levels/").json() if r["name"] == name)


def supplier(client, name="Nandini Milk", **kw):
    r = client.post("/api/inventory/suppliers/", {"name": name, "phone": "98450 12345", **kw}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def purchase(client, shop, sup, lines, invoice="INV-1"):  # noqa: F811
    r = client.post("/api/inventory/purchases/", {
        "location": str(shop["location"].id), "supplier": sup["id"], "invoice_number": invoice,
        "invoice_date": timezone.localdate().isoformat(), "lines": lines}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def test_sales_use_stock_by_recipe_and_a_cancelled_bill_puts_it_back(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    batter = stock(owner, "Dosa batter", "kg", cost_per_unit_paise=6000)
    potato = stock(owner, "Potato", "kg", cost_per_unit_paise=3000)
    dosa = shop["items"]["Masala dosa"].id
    r = owner.put(f"/api/inventory/recipes/{dosa}/", {"lines": [
        {"stock_item": batter["id"], "qty": "0.15"}, {"stock_item": potato["id"], "qty": "0.1"}]}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["sizes"][0]["recipe_cost_paise"] == 1200  # 0.15 x ₹60 + 0.1 x ₹30
    assert r.json()["cost_changes"][0]["new_paise"] == 1200  # the item's cost now follows its recipe

    paid = bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}])
    batter_now, potato_now = level(owner, "Dosa batter"), level(owner, "Potato")
    assert batter_now["on_hand"] == 0 and batter_now["unrecorded"] == 0.3  # sold beyond the books: shown, not negative
    assert potato_now["unrecorded"] == 0.2
    moves = owner.get(f"/api/inventory/items/{batter['id']}/movements/").json()
    assert moves[0]["kind"] == "sale" and moves[0]["bill_number"] == paid.json()["order"]["bill_number"]
    owner.post(f"/api/orders/{paid.json()['order']['id']}/void/", {"reason": "Wrong table"}, format="json")
    assert level(owner, "Dosa batter")["unrecorded"] == 0


def test_a_purchase_adds_stock_moves_costs_and_records_what_is_owed(shop, api):  # noqa: F811
    owner, manager, cashier = (api(shop[k], shop["tenant"]) for k in ("owner", "manager", "cashier"))
    milk = stock(owner, "Milk", "l", cost_per_unit_paise=5000)
    coffee = shop["items"]["Filter coffee"]
    owner.put(f"/api/inventory/recipes/{coffee.id}/", {"lines": [{"stock_item": milk["id"], "qty": "0.1"}]},
              format="json")
    sup = supplier(owner, credit_days=0)
    draft = purchase(manager, shop, sup, [{"stock_item": milk["id"], "qty": "20", "amount_paise": 112000,
                                           "gst_paise": 0}])
    assert draft["status"] == "draft" and draft["total_paise"] == 112000
    posted = manager.post(f"/api/inventory/purchases/{draft['id']}/post/").json()
    assert posted["purchase"]["status"] == "posted"
    assert posted["cost_changes"][0]["change_pct"] == 12.0  # ₹50 → ₹56 a litre
    assert posted["item_cost_changes"][0] == {"item": "Filter coffee", "old_paise": 500, "new_paise": 560}
    assert level(owner, "Milk")["on_hand"] == 20
    with tenant_context(shop["tenant"].id):
        from catalog.models import PriceChange

        assert PriceChange.objects.filter(item_id=coffee.id, source="recipe").exists()

    again = manager.post("/api/inventory/purchases/", {
        "location": str(shop["location"].id), "supplier": sup["id"], "invoice_number": "INV-1",
        "invoice_date": timezone.localdate().isoformat(), "lines": [{"stock_item": milk["id"], "qty": "5",
                                                                     "amount_paise": 28000}]}, format="json")
    assert again.status_code == 400 and "already entered" in str(again.json()["invoice_number"])
    owed = {s["name"]: s for s in owner.get("/api/inventory/suppliers/balances/").json()}
    assert owed["Nandini Milk"]["balance_paise"] == 112000
    owner.post(f"/api/inventory/suppliers/{sup['id']}/pay/", {"amount_paise": 50000, "method": "upi"}, format="json")
    assert owner.get("/api/inventory/suppliers/balances/").json()[0]["balance_paise"] == 62000

    assert cashier.post(f"/api/inventory/purchases/{draft['id']}/reverse/", {"reason": "x"}, format="json").status_code == 403
    assert owner.post(f"/api/inventory/purchases/{draft['id']}/reverse/", {"reason": "Wrong supplier"},
                      format="json").status_code == 200
    assert level(owner, "Milk")["on_hand"] == 0


def test_low_stock_becomes_a_whatsapp_order_and_receiving_starts_a_purchase(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    sup = supplier(owner, lead_days=1)
    milk = stock(owner, "Milk", "l", cost_per_unit_paise=5600, par_level="20", supplier=sup["id"], pack_size="1",
                 pack_name="1 L packet")
    stock(owner, "Sugar", "kg", par_level="5")  # no supplier, no stock: out, listed on its own
    first = purchase(owner, shop, sup, [{"stock_item": milk["id"], "qty": "6", "amount_paise": 33600}])
    owner.post(f"/api/inventory/purchases/{first['id']}/post/")
    assert level(owner, "Milk")["state"] == "low" and level(owner, "Milk")["reorder_qty"] == 14
    assert level(owner, "Sugar")["state"] == "out"
    groups = owner.get("/api/inventory/orders/suggestions/").json()
    assert groups[0]["supplier_name"] == "Nandini Milk" and groups[0]["lines"][0]["qty"] == 14
    po = owner.post("/api/inventory/orders/from-suggestions/", {"supplier": sup["id"]}, format="json").json()
    assert po["number"] == 1001 and "Milk: 14 L (14 x 1 L packet)" in po["message"]
    assert po["whatsapp_url"].startswith("https://wa.me/919845012345?text=")
    owner.post(f"/api/inventory/orders/{po['id']}/sent/")
    received = owner.post(f"/api/inventory/orders/{po['id']}/receive/").json()
    assert received["status"] == "draft" and received["order_number"] == 1001 and received["total_paise"] == 78400
    owner.post(f"/api/inventory/purchases/{received['id']}/post/")
    assert owner.get(f"/api/inventory/orders/{po['id']}/").json()["status"] == "received"
    assert level(owner, "Milk")["state"] == "ok"


def test_staff_record_wastage_and_a_count_makes_the_books_match(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    milk = stock(owner, "Milk", "l", cost_per_unit_paise=5600)
    owner.post("/api/inventory/purchases/", {"location": str(shop["location"].id), "invoice_date":
               timezone.localdate().isoformat(), "lines": [{"stock_item": milk["id"], "qty": "10",
                                                            "amount_paise": 56000}]}, format="json")
    draft = owner.get("/api/inventory/purchases/?status=draft").json()[0]
    owner.post(f"/api/inventory/purchases/{draft['id']}/post/")
    r = cashier.post("/api/inventory/wastage/", {"stock_item": milk["id"], "qty": "1.5", "reason": "spoiled"},
                     format="json")
    assert r.status_code == 201 and level(owner, "Milk")["on_hand"] == 8.5
    assert cashier.post("/api/inventory/items/", {"name": "Tea", "unit": "kg"}, format="json").status_code == 403

    count = cashier.post("/api/inventory/counts/", {"items": [milk["id"]]}, format="json").json()
    assert count["full"] is False and count["lines"][0]["book"] is None  # a blind count
    cashier.post(f"/api/inventory/counts/{count['id']}/save/", {"lines": [
        {"stock_item": milk["id"], "counted": "8", "reason": "Spilt while pouring"}]}, format="json")
    assert cashier.post(f"/api/inventory/counts/{count['id']}/finish/").status_code == 403  # a manager closes it
    done = owner.post(f"/api/inventory/counts/{count['id']}/finish/").json()
    assert done["variance"][0]["difference"] == -0.5 and done["short_value_paise"] == 2800
    assert level(owner, "Milk")["on_hand"] == 8


def test_ready_to_sell_items_and_the_ai_and_home_see_stock(shop, api):  # noqa: F811
    from ai import action_tools, tools
    from ai.models import PendingAction
    from home.services import feed

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    brownie = shop["items"]["Chocolate brownie"]
    made = owner.post("/api/inventory/items/ready-to-sell/", {"items": [str(brownie.id)]}, format="json").json()
    assert made[0]["kind"] == "ready" and made[0]["unit"] == "pc"
    owner.patch(f"/api/inventory/items/{made[0]['id']}/", {"par_level": "10"}, format="json")
    sup = supplier(owner, "Sweet Tooth Bakery")
    owner.patch(f"/api/inventory/items/{made[0]['id']}/", {"supplier": sup["id"]}, format="json")
    bill(cashier, shop, [line(shop, "Chocolate brownie")], payments=[{"method": "upi", "amount_paise": 12000}])
    assert level(owner, "Chocolate brownie")["unrecorded"] == 1 and level(owner, "Chocolate brownie")["state"] == "out"

    perms = frozenset({"inventory.stock.view", "inventory.stock.manage"})
    with tenant_context(shop["tenant"].id):
        assert "stock_out" in {i["kind"] for i in feed(set(perms))}
        status = tools.run("stock_status", {}, tenant=shop["tenant"], perms=perms)
        assert status["out_of_stock"][0]["name"] == "Chocolate brownie"
        assert "error" in tools.run("stock_status", {}, tenant=shop["tenant"], perms=frozenset())
        from tenancy.models import Membership

        member = Membership.objects.get(user=shop["owner"])
        created: list = []
        r = action_tools.run("draft_purchase_order", {"supplier": "sweet"}, membership=member, created=created)
        assert r["status"] == "waiting_for_confirmation" and "Chocolate brownie" in r["summary"]
        action = PendingAction.objects.get(id=r["action_id"])
        done = action_tools.confirm(action, member, perms)
        assert "Order #1001" in done.summary
