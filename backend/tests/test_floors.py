"""Floors, then tables on each floor, then the seats at each table: seat a party, move them, join tables, covers."""

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def tables(client, shop):  # noqa: F811
    board = client.get(f"/api/resources/board/?location={shop['location'].id}").json()
    return board, {t["name"]: t for f in board["floors"] for t in f["tables"]}


def test_a_cafe_starts_with_its_tables_on_the_ground_floor_and_can_add_a_terrace(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    board, by_name = tables(cashier, shop)
    assert [f["name"] for f in board["floors"]] == ["Ground floor"]
    assert len(board["floors"][0]["tables"]) == 6 and board["seats"] == 24 and board["free"] == 6
    assert by_name["Table 1"]["seats"] == [{"n": n, "taken": False} for n in range(1, 5)]

    loc = str(shop["location"].id)
    assert cashier.post("/api/floors/", {"location": loc, "name": "Terrace"}, format="json").status_code == 403
    terrace = owner.post("/api/floors/", {"location": loc, "name": "Terrace", "position": 1}, format="json").json()
    owner.post("/api/resources/", {"location": loc, "name": "Terrace 1", "kind": "table", "capacity": 2,
                                   "floor": terrace["id"]}, format="json")
    board, by_name = tables(cashier, shop)
    assert [f["name"] for f in board["floors"]] == ["Ground floor", "Terrace"]
    assert board["floors"][1]["tables"][0]["name"] == "Terrace 1" and board["seats"] == 26
    assert owner.delete(f"/api/floors/{terrace['id']}/").status_code == 204
    board, by_name = tables(cashier, shop)
    assert board["floors"][-1]["name"] == "" and by_name["Terrace 1"]  # its table stays, without a floor


def test_seating_a_party_fills_seats_and_the_bill_carries_the_guests(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    _, by_name = tables(cashier, shop)
    t2 = by_name["Table 2"]
    assert cashier.post(f"/api/resources/{t2['id']}/seat/", {"guests": 3}, format="json").status_code == 200
    assert cashier.post(f"/api/resources/{t2['id']}/seat/", {"guests": 2}, format="json").status_code == 400  # taken
    held = bill(cashier, shop, [line(shop, "Masala dosa", 3)], resource=t2["id"], hold=True, mode="dine_in").json()
    assert held["order"]["covers"] == 3
    board, by_name = tables(cashier, shop)
    row = by_name["Table 2"]
    assert row["status"] == "in_use" and row["guests"] == 3 and row["waiter_name"] == "Cashier"
    assert [s["taken"] for s in row["seats"]] == [True, True, True, False]
    assert row["bill"]["total_paise"] == held["order"]["total_paise"] and board["guests"] == 3
    cashier.post(f"/api/resources/{t2['id']}/guests/", {"guests": 5}, format="json")  # one more pulled up a chair
    _, by_name = tables(cashier, shop)
    assert len(by_name["Table 2"]["seats"]) == 5 and by_name["Table 2"]["seats"][-1]["extra"] is True
    paid = bill(cashier, shop, [line(shop, "Masala dosa", 3)], order=held["order"]["id"], resource=t2["id"],
                payments=[{"method": "upi", "amount_paise": held["order"]["total_paise"]}]).json()["order"]
    assert paid["covers"] == 5
    _, by_name = tables(cashier, shop)
    assert by_name["Table 2"]["status"] == "needs_cleaning" and by_name["Table 2"]["guests"] == 0


def test_move_a_party_and_join_tables_for_a_big_group(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    _, by_name = tables(cashier, shop)
    t1, t3, t4 = by_name["Table 1"]["id"], by_name["Table 3"]["id"], by_name["Table 4"]["id"]
    cashier.post(f"/api/resources/{t1}/seat/", {"guests": 2}, format="json")
    held = bill(cashier, shop, [line(shop, "Filter coffee", 2)], resource=t1, hold=True).json()["order"]
    assert cashier.post(f"/api/resources/{t1}/move/", {"to": t1}, format="json").status_code == 400
    moved = cashier.post(f"/api/resources/{t1}/move/", {"to": t3}, format="json")
    assert moved.status_code == 200 and moved.json()["guests"] == 2
    _, by_name = tables(cashier, shop)
    assert by_name["Table 1"]["status"] == "needs_cleaning" and by_name["Table 3"]["bill"]["order"] == held["id"]

    assert cashier.post(f"/api/resources/{t3}/join/", {"to": t1}, format="json").status_code == 400  # not free
    assert cashier.post(f"/api/resources/{t3}/join/", {"to": t4}, format="json").status_code == 200
    cashier.post(f"/api/resources/{t3}/guests/", {"guests": 7}, format="json")
    _, by_name = tables(cashier, shop)
    assert by_name["Table 4"]["joined_to_name"] == "Table 3" and by_name["Table 3"]["joined"] == ["Table 4"]
    assert sum(s["taken"] for s in by_name["Table 3"]["seats"]) == 4
    assert sum(s["taken"] for s in by_name["Table 4"]["seats"]) == 3  # the group spills onto the joined table
    more = bill(cashier, shop, [line(shop, "Filter coffee", 2), line(shop, "Masala dosa")], order=held["id"],
                resource=t4, hold=True).json()["order"]  # ordering from the joined table lands on the one bill
    assert more["resource"] == t3
    bill(cashier, shop, [line(shop, "Filter coffee", 2), line(shop, "Masala dosa")], order=held["id"], resource=t3,
         payments=[{"method": "cash", "amount_paise": more["total_paise"]}])
    _, by_name = tables(cashier, shop)
    assert {by_name["Table 3"]["status"], by_name["Table 4"]["status"]} == {"needs_cleaning"}
    assert by_name["Table 4"]["joined_to"] is None


def test_paying_first_at_the_counter_keeps_the_table_taken(shop, api):  # noqa: F811
    from ai import tools

    cashier = api(shop["cashier"], shop["tenant"])
    _, by_name = tables(cashier, shop)
    t5 = by_name["Table 5"]["id"]
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], resource=t5, covers=2, mode="dine_in",
         payments=[{"method": "upi", "amount_paise": 22000}])
    _, by_name = tables(cashier, shop)
    assert by_name["Table 5"]["status"] == "in_use" and by_name["Table 5"]["guests"] == 2  # they're about to eat
    with tenant_context(shop["tenant"].id):
        now = tools.run("floor_and_checklists", {}, tenant=shop["tenant"])["tables_now"]
    assert now["guests"] == 2 and now["floors"][0]["seated"][0]["table"] == "Table 5"
    cashier.post(f"/api/resources/{t5}/transition/", {"to": "needs_cleaning"}, format="json")  # they left
    _, by_name = tables(cashier, shop)
    assert by_name["Table 5"]["guests"] == 0
