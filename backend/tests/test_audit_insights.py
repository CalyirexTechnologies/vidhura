"""The audit log as a watchdog: modules, risky entries, filters, unusual patterns and the AI's view."""

import pytest

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_risky_entries_are_flagged_filtered_and_unusual_patterns_found(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    for _ in range(3):  # the cashier cancels three fresh bills in a day
        paid = bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}])
        cashier.post(f"/api/orders/{paid.json()['order']['id']}/void/", {"reason": "Wrong item"}, format="json")
    rows = owner.get("/api/audit/?risky=1").json()["results"]
    assert len(rows) == 3 and {r["risk"] for r in rows} == {"Bill cancelled"} and rows[0]["module"] == "billing"
    people = owner.get("/api/audit/filters/").json()["people"]
    cashier_id = next(p["membership_id"] for p in people if p["name"] == "Cashier")
    assert owner.get(f"/api/audit/?person={cashier_id}&module=billing").json()["count"] >= 6  # 3 paid + 3 cancelled, and more
    assert owner.get("/api/audit/?module=menu").json()["count"] == 0
    summary = owner.get("/api/audit/summary/?days=1").json()
    assert summary["by_person"][0]["person"] == "Cashier" and summary["by_person"][0]["count"] == 3
    assert summary["unusual_today"][0]["today"] == 3 and "usually none" in summary["unusual_today"][0]["text"]
    csv = owner.get("/api/audit/export/?risky=1")
    assert csv.status_code == 200 and b"Bill cancelled" in csv.content
    assert cashier.get("/api/audit/").status_code == 403
    with tenant_context(shop["tenant"].id):
        from ai import tools

        seen = tools.run("audit_check", {"days": 1}, tenant=shop["tenant"], perms=frozenset({"audit.log.view"}))
        assert seen["risky"] == 3
        assert "error" in tools.run("audit_check", {}, tenant=shop["tenant"], perms=frozenset())
        from home.digest import build

        assert "Worth a look: Cashier: 3 × bill cancelled today" in build()["text"]
