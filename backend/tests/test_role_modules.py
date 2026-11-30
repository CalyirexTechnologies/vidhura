"""Roles as modules: Off / View / Use / Manage per module, and nobody gives more than their own role has."""

import pytest

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_roles_read_as_modules_and_change_by_level(shop, api):  # noqa: F811
    owner, manager = api(shop["owner"], shop["tenant"]), api(shop["manager"], shop["tenant"])
    grid = owner.get("/api/roles/modules/").json()
    roles = {r["key"]: r for r in grid["roles"]}
    assert roles["owner"]["editable"] is False and roles["owner"]["modules"]["sales"]["level"] == "manage"
    assert roles["cashier"]["modules"]["sales"]["level"] == "use"  # bills customers, opens the drawer
    assert roles["cashier"]["modules"]["money"]["level"] in ("use", "off")
    assert "Bill customers" in next(m for m in grid["modules"] if m["key"] == "sales")["levels"]["use"]
    cashier_id = roles["cashier"]["id"]
    grid = owner.put(f"/api/roles/{cashier_id}/modules/", {"levels": {"reports": "view"}}, format="json").json()
    assert next(r for r in grid["roles"] if r["key"] == "cashier")["modules"]["reports"]["level"] == "view"
    assert owner.put(f"/api/roles/{roles['owner']['id']}/modules/", {"levels": {"sales": "off"}},
                     format="json").status_code == 400
    # a manager can't hand out what they don't have (audit log is owner-level here)
    r = manager.put(f"/api/roles/{cashier_id}/modules/", {"levels": {"business": "manage"}}, format="json")
    assert r.status_code == 403
    made = owner.post("/api/roles/modules/", {"name": "Shift lead", "copy_from": cashier_id,
                                              "levels": {"tasks": "manage"}}, format="json")
    assert made.status_code == 201
    lead = next(r for r in made.json()["roles"] if r["name"] == "Shift lead")
    assert lead["modules"]["tasks"]["level"] == "manage" and lead["modules"]["sales"]["level"] == "use"
