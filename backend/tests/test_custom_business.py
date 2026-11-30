""""Not listed" at sign-up: a cinema or a pharmacy names its own kind of business, picks the modules it needs and
says what its customers and items are called. Only modules that are built can be picked; Google never suggests it."""

import pytest

from catalog.models import Item
from core.context import tenant_context
from resources.models import Resource
from tasks.models import Checklist
from tenancy.models import Tenant, TenantModule
from tenancy.modules import CORE_MODULE_KEYS, MODULES, PICKABLE_MODULE_KEYS
from tenancy.templates import singular

pytestmark = pytest.mark.django_db


def owner_client(api, make_user):
    client = api(make_user("Cinema Owner"))
    assert client.patch("/api/me/", {"accept_terms": True}, format="json").status_code == 200
    return client


def sign_up(client, **extra):
    body = {"name": "Shree Talkies", "template": "custom", "language": "en",
            "location": {"name": "Main", "city": "Mysuru", "state_code": "29"}, **extra}
    return client.post("/api/businesses/", body, format="json")


def test_not_listed_is_offered_with_its_own_defaults(api, make_user):
    templates = {t["key"]: t for t in api(make_user()).get("/api/templates/").json()}
    custom = templates["custom"]
    assert custom["available"] is True
    assert custom["vocabulary"] == {}  # the usual words: Customers, Items, Catalogue, Resources
    assert set(custom["modules"]) <= PICKABLE_MODULE_KEYS

    choices = {m["key"]: m for m in api(make_user()).get("/api/meta/modules/").json()}
    assert set(choices) == set(MODULES)
    assert {k for k, m in choices.items() if m["core"]} == CORE_MODULE_KEYS
    assert {k for k, m in choices.items() if not m["core"] and m["available"]} == PICKABLE_MODULE_KEYS
    assert "{" not in choices["customers"]["label"]  # wording placeholders filled in


def test_sign_up_turns_on_exactly_the_picked_modules(api, make_user):
    client = owner_client(api, make_user)
    made = sign_up(client, business_kind="  Cinema ", modules=["floor", "receipt_ads", "floor"],
                   vocabulary={"customers": "Moviegoers", "items": "Tickets", "catalog": "Shows & snacks",
                               "resources": "Screens"})
    assert made.status_code == 201, made.json()
    tenant_id = made.json()["id"]
    client.defaults["HTTP_X_TENANT_ID"] = tenant_id

    with tenant_context(tenant_id):
        switched = set(TenantModule.objects.filter(enabled=True).values_list("key", flat=True))
        assert switched == {"floor", "receipt_ads"}
        # Every other switchable module has its row, switched off, so Settings → Modules can turn it on later.
        assert set(TenantModule.objects.values_list("key", flat=True)) == {k for k, m in MODULES.items() if not m.core}
        tenant = Tenant.objects.get(id=tenant_id)
        assert tenant.business_kind == "Cinema"
        assert tenant.vocabulary == {"customers": "Moviegoers", "customer": "Moviegoer", "item": "Ticket",
                                     "catalog": "Shows & snacks", "resources": "Screens", "resource": "Screen"}
        # Generic starter: no made-up menu or tables, but the everyday checklists.
        assert not Item.objects.exists() and not Resource.objects.exists()
        assert set(Checklist.objects.values_list("kind", flat=True)) >= {"opening", "closing"}
        assert {"Washroom rounds", "Fire safety (monthly)"} <= set(Checklist.objects.values_list("name", flat=True))

    session = client.get("/api/session/").json()
    assert session["tenant"]["template"] == "custom"
    assert session["tenant"]["business_kind"] == "Cinema"
    vocab = session["tenant"]["vocabulary"]
    assert (vocab["customers"], vocab["item"], vocab["catalog"], vocab["resource"]) == (
        "Moviegoers", "Ticket", "Shows & snacks", "Screen")
    assert vocab["bookings"] == "Bookings"  # what they did not name keeps the usual word
    enabled = {m["key"] for m in session["modules"] if m["enabled"]}
    assert enabled == CORE_MODULE_KEYS | {"floor", "receipt_ads"}
    nav = {i["key"]: i["label"] for g in session["nav"] for i in g["items"]}
    assert nav["customers"] == "Moviegoers" and nav["catalog"] == "Shows & snacks"
    assert "kitchen" not in nav and "inventory" not in nav  # not picked, not in the menu

    business = next(b for b in client.get("/api/me/").json()["businesses"] if b["id"] == tenant_id)
    assert business["business_kind"] == "Cinema"

    # Changed later in Settings → Modules, as for any business.
    assert client.patch("/api/modules/inventory/", {"enabled": True}, format="json").status_code == 200
    assert "inventory" in {m["key"] for m in client.get("/api/session/").json()["modules"] if m["enabled"]}


def test_only_core_modules_when_none_picked_and_usual_words_by_default(api, make_user):
    client = owner_client(api, make_user)
    made = sign_up(client, business_kind="Pharmacy", modules=[])
    assert made.status_code == 201, made.json()
    with tenant_context(made.json()["id"]):
        assert not TenantModule.objects.filter(enabled=True).exists()
        assert Tenant.objects.get().vocabulary == {}
    client.defaults["HTTP_X_TENANT_ID"] = made.json()["id"]
    vocab = client.get("/api/session/").json()["tenant"]["vocabulary"]
    assert (vocab["customers"], vocab["item"], vocab["catalog"], vocab["resources"]) == (
        "Customers", "Item", "Catalogue", "Resources")


def test_template_modules_are_used_when_none_are_sent(api, make_user):
    client = owner_client(api, make_user)
    made = sign_up(client, business_kind="Optician")
    assert made.status_code == 201, made.json()
    with tenant_context(made.json()["id"]):
        assert set(TenantModule.objects.filter(enabled=True).values_list("key", flat=True)) == {
            "inventory", "marketing", "loyalty"}


@pytest.mark.parametrize("modules", [
    ["store"],  # not built yet
    ["appointments", "inventory"],  # one unavailable among good ones
    ["sales"],  # core: always on, not something to switch
    ["cinema_tickets"],  # no such module
])
def test_unknown_unavailable_or_core_modules_are_refused(api, make_user, modules):
    client = owner_client(api, make_user)
    made = sign_up(client, business_kind="Cinema", modules=modules)
    assert made.status_code == 400
    assert "modules" in made.json()
    assert not client.get("/api/me/").json()["businesses"]  # nothing half-made


def test_not_listed_needs_a_name_for_the_kind_of_business(api, make_user):
    client = owner_client(api, make_user)
    for kind in (None, "", "   "):
        made = sign_up(client, **({} if kind is None else {"business_kind": kind}), modules=["inventory"])
        assert made.status_code == 400
        assert "business_kind" in made.json()


def test_listed_templates_keep_their_own_modules(api, make_user):
    client = owner_client(api, make_user)
    made = client.post("/api/businesses/", {"name": "Brew Co", "template": "cafe", "language": "en",
                                            "location": {"name": "Main", "city": "Mysuru", "state_code": "29"}},
                       format="json")
    assert made.status_code == 201
    with tenant_context(made.json()["id"]):
        assert Tenant.objects.get().business_kind == ""
        assert {"tables", "inventory"} <= set(TenantModule.objects.filter(enabled=True).values_list("key", flat=True))


@pytest.mark.parametrize(("plural", "one"), [
    ("Seats", "Seat"), ("Patients", "Patient"), ("Classes", "Class"), ("Parties", "Party"), ("Dishes", "Dish"),
    ("Spa rooms", "Spa room"), ("Chairs & rooms", "Chairs & rooms"), ("Glass", "Glass"), ("Staff", "Staff"),
    ("मरीज़", "मरीज़"), ("Bus", "Bus"),
])
def test_singular_words(plural, one):
    assert singular(plural) == one


@pytest.mark.parametrize(("primary", "types"), [
    ("movie_theater", ["movie_theater", "point_of_interest"]),
    ("pharmacy", ["pharmacy", "health", "store"]),
    ("", []),
    ("", ["point_of_interest", "establishment"]),
    ("custom", ["custom"]),
])
def test_google_never_suggests_not_listed(primary, types):
    from integrations.google import suggest_template

    assert suggest_template(primary, types) != "custom"
