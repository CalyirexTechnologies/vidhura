"""The four newer business types: kirana / general store, bakery & sweets, clothing / boutique and gym / fitness studio.

Signing up with each one gives its own words, a starter list with real margins, checklists that fit, and the right
things on the cleaning board. Google's place types suggest the right one at sign-up.
"""

import pytest

from catalog.models import Item, ItemVariant
from core.context import tenant_context
from resources.models import Floor, Resource
from tasks.models import Checklist
from tenancy.models import TenantModule

pytestmark = pytest.mark.django_db

AVAILABLE_MODULES = {"tables", "inventory", "floor", "marketing", "loyalty", "receipt_ads"}

EXPECTED = {
    "retail": {
        "vocabulary": {"customers": "Customers", "catalog": "Products", "item": "Product", "resources": "Counters"},
        "resources": {},
        "cleanup": set(),
        "role": ("helper", "Helper / Delivery"),
        "library": {"expiry_check", "stock_count"},
        "modules": {"inventory", "floor", "marketing", "loyalty", "receipt_ads"},
    },
    "bakery": {
        "vocabulary": {"customers": "Customers", "catalog": "Menu", "item": "Item", "resources": "Tables",
                       "bookings": "Cake orders"},
        "resources": {"table": 2},
        "cleanup": {"Clean the table"},
        "role": ("kitchen", "Baker"),
        "library": {"fssai_daily", "temperatures", "bakery_temps", "cake_orders"},
        "modules": {"tables", "inventory", "floor", "marketing", "loyalty", "receipt_ads"},
    },
    "boutique": {
        "vocabulary": {"customers": "Customers", "catalog": "Products & alterations", "item": "Product",
                       "resources": "Trial rooms"},
        "resources": {"room": 2},
        "cleanup": {"Tidy the trial room"},
        "role": ("service_staff", "Tailor"),
        "library": {"trial_room_tidy", "alterations_due"},
        "modules": {"inventory", "floor", "marketing", "loyalty", "receipt_ads"},
    },
    "gym": {
        "vocabulary": {"customer": "Member", "customers": "Members", "catalog": "Plans & services", "item": "Plan",
                       "resources": "Studio & machines"},
        "resources": {"station": 5, "room": 1},
        "cleanup": {"Wipe down the machine", "Reset the studio"},
        "role": ("service_staff", "Trainer"),
        "library": {"equipment_wipe", "locker_hygiene"},
        "modules": {"inventory", "floor", "marketing", "loyalty", "receipt_ads"},
    },
}
# Lists made for one kind of business that must not show up for another.
OTHERS_ONLY = {"salon_hygiene", "coffee_machine", "fssai_daily", "bakery_temps", "cake_orders", "expiry_check",
               "stock_count", "trial_room_tidy", "alterations_due", "equipment_wipe", "locker_hygiene"}


def sign_up(api, make_user, key: str):
    person = make_user(f"Owner {key}")
    client = api(person)
    assert client.patch("/api/me/", {"accept_terms": True}, format="json").status_code == 200
    made = client.post("/api/businesses/", {"name": f"New {key} business", "template": key, "language": "en",
                                            "location": {"name": "Main", "city": "Mysuru", "state_code": "29"}},
                       format="json")
    assert made.status_code == 201, made.json()
    tenant_id = made.json()["id"]
    client.defaults["HTTP_X_TENANT_ID"] = tenant_id
    return client, tenant_id


def test_sign_up_offers_six_kinds_of_business(api, make_user):
    templates = {t["key"]: t for t in api(make_user()).get("/api/templates/").json()}
    # Plus "Not listed" (custom) for everything else; see test_custom_business.py.
    assert {k for k, t in templates.items() if t["available"]} == {"cafe", "salon", "retail", "bakery", "boutique", "gym",
                                                                    "custom"}
    assert templates["services"]["available"] is False
    assert templates["retail"]["label"] == "Kirana / General store"
    assert templates["gym"]["vocabulary"]["customers"] == "Members"
    assert "expir" not in templates["gym"]["description"].lower()  # no promise of membership expiry tracking


@pytest.mark.parametrize("key", list(EXPECTED))
def test_each_new_kind_starts_ready_to_use(api, make_user, key):
    want = EXPECTED[key]
    client, tenant_id = sign_up(api, make_user, key)

    session = client.get("/api/session/").json()
    assert session["tenant"]["template"] == key
    assert want["vocabulary"].items() <= session["tenant"]["vocabulary"].items()
    nav = {i["key"]: i["label"] for g in session["nav"] for i in g["items"]}
    assert nav["catalog"] == want["vocabulary"]["catalog"] and nav["floor_board"] == want["vocabulary"]["resources"]

    with tenant_context(tenant_id):
        # A real starter list: 15-25 items, each selling above what it costs, so margins make sense from day one.
        items = list(Item.objects.all())
        assert 15 <= len(items) <= 25
        assert all(i.cost_paise is not None and 0 < i.cost_paise < i.price_paise for i in items)
        assert all(0 < v.cost_paise < v.price_paise for v in ItemVariant.objects.all())
        assert len({i.category_id for i in items}) >= 3

        # Opening and closing lists every day, plus a cleanup list for each kind on the board.
        kinds = set(Checklist.objects.values_list("kind", flat=True))
        assert {"opening", "closing"} <= kinds
        assert set(Checklist.objects.filter(kind="cleanup").values_list("name", flat=True)) == want["cleanup"]

        on_board = {}
        for kind in Resource.objects.values_list("kind", flat=True):
            on_board[kind] = on_board.get(kind, 0) + 1
        assert on_board == want["resources"]
        assert Floor.objects.exists() == ("table" in want["resources"])  # tables sit on a floor

        enabled = set(TenantModule.objects.filter(enabled=True).values_list("key", flat=True))
        assert enabled & AVAILABLE_MODULES == want["modules"]

    role_key, role_name = want["role"]
    roles = {r["key"]: r["name"] for r in client.get("/api/roles/").json()}
    assert roles[role_key] == role_name

    library = {t["key"] for t in client.get("/api/checklists/templates/").json()}
    assert want["library"] <= library
    assert not (OTHERS_ONLY - want["library"]) & library
    assert {"washroom_rounds", "fire_safety"} <= library  # the lists every business can use


def test_gym_plans_are_services_and_bakery_calls_tokens(api, make_user):
    _, gym = sign_up(api, make_user, "gym")
    with tenant_context(gym):
        assert Item.objects.get(name="Monthly plan").kind == "service"
        assert Item.objects.get(name="Day pass").tax_bp == 500  # fitness services: 5% since 22 Sep 2025
        assert Item.objects.filter(kind="product").count() < Item.objects.filter(kind="service").count()
    _, boutique = sign_up(api, make_user, "boutique")
    with tenant_context(boutique):
        assert Item.objects.filter(name__startswith="Cotton kurti, blue").count() == 3  # one item per size
        assert Item.objects.filter(category__name="Alterations", kind="service").count() >= 3
    _, bakery = sign_up(api, make_user, "bakery")
    from sales.models import SalesSettings

    with tenant_context(bakery):
        assert SalesSettings.objects.get().token_numbers is True  # counter orders get a token number


@pytest.mark.parametrize(("primary", "types", "expected"), [
    ("bakery", ["bakery", "cafe", "food", "store"], "bakery"),
    ("", ["bakery", "food", "store"], "bakery"),
    ("cafe", ["cafe", "bakery", "food"], "cafe"),  # the main type wins: a café that bakes is a café
    ("grocery_or_supermarket", ["grocery_or_supermarket", "supermarket", "food", "store"], "retail"),
    ("", ["grocery_or_supermarket", "supermarket", "food", "store"], "retail"),
    ("supermarket", ["supermarket", "food"], "retail"),
    ("convenience_store", ["convenience_store", "food", "store"], "retail"),
    ("store", ["store", "point_of_interest"], "retail"),
    ("store", ["store", "clothing_store"], "boutique"),  # a vague main type gives way to a specific one
    ("clothing_store", ["clothing_store", "store"], "boutique"),
    ("shoe_store", ["shoe_store", "store"], "boutique"),
    ("jewelry_store", ["jewelry_store", "store"], "boutique"),
    ("gym", ["gym", "health", "point_of_interest"], "gym"),
    ("fitness_center", ["fitness_center", "gym", "sports_activity_location"], "gym"),
    ("yoga_studio", ["yoga_studio", "health"], "gym"),
    ("sports_club", ["sports_club"], "gym"),
    ("gym", ["gym", "spa"], "gym"),  # a gym with a spa is a gym
    ("spa", ["spa", "gym"], "salon"),
    ("hair_salon", ["hair_salon", "beauty_salon", "store"], "salon"),
    ("south_indian_restaurant", ["restaurant", "food"], "cafe"),
    ("", ["food"], "cafe"),
    ("electronics_store", ["electronics_store", "store"], "retail"),
    ("plumber", ["plumber", "point_of_interest"], "services"),
])
def test_google_types_suggest_the_right_kind(primary, types, expected):
    from integrations.google import suggest_template

    assert suggest_template(primary, types) == expected
