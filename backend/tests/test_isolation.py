"""Spec §4.2: one business can never see or write another business's data, at any layer."""

import pytest
from django.db import connection, transaction

from core.context import CrossTenantWrite, TenantContextMissing, tenant_context
from tenancy.models import Location, Membership, Tenant

pytestmark = pytest.mark.django_db


@pytest.fixture
def two_businesses(make_user, make_business, add_location):
    a_owner, b_owner = make_user("Nisha"), make_user("Bala")
    a, b = make_business(a_owner, "cafe", "A Café"), make_business(b_owner, "salon", "B Salon")
    add_location(a, "A Second")
    return a, b, a_owner, b_owner


def raw_count(table: str) -> int:
    with connection.cursor() as cur:
        cur.execute(f'SELECT count(*) FROM "{table}"')
        return cur.fetchone()[0]


def test_app_role_cannot_bypass_rls():
    with connection.cursor() as cur:
        cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        assert cur.fetchone() == (False, False)


def test_app_layer_scopes_and_fails_closed(two_businesses):
    a, b, *_ = two_businesses
    with tenant_context(a.id):
        assert Location.objects.count() == 2
    with tenant_context(b.id):
        assert Location.objects.count() == 1
    with pytest.raises(TenantContextMissing):
        Location.objects.count()


def test_database_layer_scopes_even_raw_sql(two_businesses):
    a, b, *_ = two_businesses
    with tenant_context(a.id):
        assert raw_count("tenancy_location") == 2  # raw SQL, no ORM filter: RLS alone
    with tenant_context(b.id):
        assert raw_count("tenancy_location") == 1
    with tenant_context(None):
        assert raw_count("tenancy_location") == 0  # no tenant -> no rows
        assert raw_count("tenancy_tenant") == 0


def test_unfiltered_manager_is_still_protected_by_rls(two_businesses):
    a, *_ = two_businesses
    with tenant_context(a.id):
        assert Location.all_objects.count() == 2  # all_objects skips the app filter, RLS still applies


def test_database_rejects_writing_rows_for_another_tenant(two_businesses):
    a, b, *_ = two_businesses
    with tenant_context(a.id):
        with pytest.raises(Exception, match="row-level security"), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(
                    "INSERT INTO tenancy_location (id, tenant_id, name, code, address_line1, address_line2, city, "
                    "state_code, pincode, gstin, phone, timezone, is_active, created_at, updated_at) VALUES "
                    "(gen_random_uuid(), %s, 'Sneaky', 'SNK', '', '', 'X', '29', '', '', '', 'Asia/Kolkata', true, "
                    "now(), now())",
                    [str(b.id)],
                )


def test_app_layer_rejects_cross_tenant_save(two_businesses):
    a, b, *_ = two_businesses
    with tenant_context(b.id):
        loc = Location.objects.first()
    with tenant_context(a.id):
        loc.name = "Hijacked"
        with pytest.raises(CrossTenantWrite):
            loc.save()


def test_person_sees_only_their_own_memberships_and_businesses(two_businesses, add_member):
    a, b, a_owner, b_owner = two_businesses
    add_member(b, a_owner, "accountant")  # Nisha is also B's accountant
    with tenant_context(None, a_owner.id):
        assert Membership.all_objects.count() == 2
        assert set(Tenant.objects.values_list("name", flat=True)) == {"A Café", "B Salon"}
    with tenant_context(None, b_owner.id):
        assert Membership.all_objects.count() == 1
        assert list(Tenant.objects.values_list("name", flat=True)) == ["B Salon"]


def test_every_tenant_table_has_forced_rls():
    """Guardrail: a model that holds business data cannot ship without row-level security."""
    from django.apps import apps

    from core.rls import rls_models

    global_ok = {"accounts.user", "accounts.otpchallenge", "accounts.loginevent"}
    ours = [m for m in apps.get_models() if m._meta.app_label in {"core", "accounts", "tenancy", "access", "audit", "metering"}]
    protected = {m._meta.label_lower for m in rls_models()}
    for model in ours:
        assert model._meta.label_lower in protected | global_ok, f"{model._meta.label} has no RLS policy"
    with connection.cursor() as cur:
        for model in rls_models():
            cur.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = %s",
                        [model._meta.db_table])
            assert cur.fetchone() == (True, True), model._meta.db_table


def test_api_cannot_reach_another_business(two_businesses, api):
    a, b, a_owner, _ = two_businesses
    with tenant_context(b.id):
        b_location = Location.objects.first()
    client = api(a_owner, b)  # Nisha asks for B's data
    assert client.get("/api/locations/").status_code == 404
    client = api(a_owner, a)
    assert {loc["name"] for loc in client.get("/api/locations/").json()} == {"Main", "A Second"}
    assert client.get(f"/api/locations/{b_location.id}/").status_code == 404
    assert client.patch(f"/api/locations/{b_location.id}/", {"name": "x"}, format="json").status_code == 404


def test_api_needs_a_business_header(two_businesses, api):
    _, _, a_owner, _ = two_businesses
    assert api(a_owner).get("/api/locations/").status_code == 400
