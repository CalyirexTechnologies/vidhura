"""Spec §6: roles, location scope, module switches, and 'nobody grants above their own role'."""

import pytest

from access.models import Role
from core.context import tenant_context

pytestmark = pytest.mark.django_db


@pytest.fixture
def cafe(make_user, make_business, add_location, add_member):
    owner = make_user("Owner")
    tenant = make_business(owner, "cafe", "Morning Mist")
    with tenant_context(tenant.id):
        from tenancy.models import Location

        main = Location.objects.get(name="Main")
    second = add_location(tenant, "Koramangala")
    manager = make_user("Manager")
    cashier = make_user("Cashier")
    add_member(tenant, manager, "location_manager", locations=[second])
    add_member(tenant, cashier, "cashier", locations=[main])
    return {"tenant": tenant, "owner": owner, "manager": manager, "cashier": cashier, "main": main, "second": second}


def test_session_lists_permissions_and_menus_by_role(cafe, api):
    owner = api(cafe["owner"], cafe["tenant"]).get("/api/session/").json()
    cashier = api(cafe["cashier"], cafe["tenant"]).get("/api/session/").json()
    assert "people.members.manage" in owner["permissions"]
    assert "people.members.manage" not in cashier["permissions"]
    assert "sales.checkout.use" in cashier["permissions"]
    owner_nav = {i["key"] for g in owner["nav"] for i in g["items"]}
    cashier_nav = {i["key"] for g in cashier["nav"] for i in g["items"]}
    assert {"settings.team", "settings.audit", "sell"} <= owner_nav
    assert "settings.team" not in cashier_nav and "sell" in cashier_nav
    assert owner["tenant"]["vocabulary"]["catalog"] == "Menu"


def test_cashier_cannot_see_team(cafe, api):
    assert api(cafe["cashier"], cafe["tenant"]).get("/api/members/").status_code == 403


def test_location_manager_only_sees_their_locations(cafe, api):
    names = {loc["name"] for loc in api(cafe["manager"], cafe["tenant"]).get("/api/locations/").json()}
    assert names == {"Koramangala"}


def test_manager_cannot_grant_a_role_above_their_own(cafe, api, make_user):
    with tenant_context(cafe["tenant"].id):
        admin_role = Role.objects.get(key="admin")
        cashier_role = Role.objects.get(key="cashier")
    client = api(cafe["manager"], cafe["tenant"])
    body = {"phone": "+919812345678", "name": "New", "all_locations": False, "location_ids": [str(cafe["second"].id)]}
    assert client.post("/api/members/", {**body, "role_id": str(admin_role.id)}, format="json").status_code == 403
    # ...and cannot place someone at a location they do not manage
    resp = client.post("/api/members/", {**body, "role_id": str(cashier_role.id),
                                         "location_ids": [str(cafe["main"].id)]}, format="json")
    assert resp.status_code == 403
    resp = client.post("/api/members/", {**body, "role_id": str(cashier_role.id)}, format="json")
    assert resp.status_code == 201, resp.json()


def test_switching_a_module_off_removes_its_permissions(cafe, api):
    owner = api(cafe["owner"], cafe["tenant"])
    assert "tables.floor.use" in owner.get("/api/session/").json()["permissions"]
    assert owner.patch("/api/modules/tables/", {"enabled": False}, format="json").status_code == 200
    assert "tables.floor.use" not in owner.get("/api/session/").json()["permissions"]
    assert owner.patch("/api/modules/sales/", {"enabled": False}, format="json").status_code == 400  # core


def test_last_owner_cannot_be_demoted(cafe, api):
    with tenant_context(cafe["tenant"].id):
        from tenancy.models import Membership

        owner_m = Membership.objects.get(user=cafe["owner"])
        admin_role = Role.objects.get(key="admin")
    resp = api(cafe["owner"], cafe["tenant"]).patch(f"/api/members/{owner_m.id}/", {"role_id": str(admin_role.id)},
                                                    format="json")
    assert resp.status_code == 400


def test_salon_template_installs_salon_roles_and_wording(make_user, make_business, api):
    owner = make_user("Meera")
    salon = make_business(owner, "salon", "Lotus Glow")
    session = api(owner, salon).get("/api/session/").json()
    roles = {r["key"]: r["name"] for r in api(owner, salon).get("/api/roles/").json()}
    assert roles["service_staff"] == "Stylist / Therapist" and "server" not in roles
    assert session["tenant"]["vocabulary"]["customers"] == "Clients"
    assert "appointments.bookings.manage" in session["permissions"]
