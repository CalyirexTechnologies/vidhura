"""Industry templates (spec §8): preset modules + wording + roles.

Offered at sign-up: café / restaurant, salon / spa, kirana / general store (key `retail`), bakery & sweets,
clothing / boutique and gym / fitness studio. Service businesses are still to come.
Anything else (a cinema, a pharmacy) is "Not listed" (key `custom`): the owner names it, picks the modules and
says what customers and items are called. Google's place types never suggest it.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class IndustryTemplate:
    key: str
    label: str
    description: str
    available: bool
    modules: tuple[str, ...]  # switchable modules turned on at sign-up
    roles: tuple[str, ...]
    vocabulary: dict = field(default_factory=dict)
    role_names: dict = field(default_factory=dict)
    first_location_label: str = "Main outlet"


_COMMON_ROLES = ("owner", "admin", "location_manager", "team_member", "accountant", "marketer", "viewer", "helper",
                 "ai_manager")

TEMPLATES: dict[str, IndustryTemplate] = {
    t.key: t
    for t in [
        IndustryTemplate(
            key="cafe",
            label="Café / Restaurant",
            description="Counter or table service, kitchen tickets, recipes, offers that fill slow hours.",
            available=True,
            modules=("tables", "inventory", "floor", "marketing", "loyalty", "store", "growth", "receipt_ads"),
            roles=(*_COMMON_ROLES, "cashier", "server", "kitchen", "inventory_keeper"),
            vocabulary={
                "customer": "Guest", "customers": "Guests", "catalog": "Menu", "item": "Dish",
                "resource": "Table", "resources": "Tables", "bookings": "Reservations",
            },
            role_names={"server": "Server"},
        ),
        IndustryTemplate(
            key="salon",
            label="Salon / Spa",
            description="Appointments, stylists, packages and memberships, rebooking reminders.",
            available=True,
            modules=("appointments", "memberships", "inventory", "floor", "marketing", "leads", "loyalty", "store", "growth",
                     "receipt_ads"),
            roles=(*_COMMON_ROLES, "front_desk", "service_staff", "inventory_keeper", "sales_executive"),
            vocabulary={
                "customer": "Client", "customers": "Clients", "catalog": "Services & products", "item": "Service",
                "resource": "Chair", "resources": "Chairs & rooms", "bookings": "Appointments",
            },
            role_names={"service_staff": "Stylist / Therapist"},
            first_location_label="Main salon",
        ),
        IndustryTemplate(
            key="retail",
            label="Kirana / General store",
            description="Stock first, udhaar for regulars, supplier purchases and fast counter bills.",
            available=True,
            modules=("inventory", "floor", "marketing", "loyalty", "store", "growth", "receipt_ads"),
            roles=(*_COMMON_ROLES, "cashier", "inventory_keeper"),
            vocabulary={
                "customer": "Customer", "customers": "Customers", "catalog": "Products", "item": "Product",
                "resource": "Counter", "resources": "Counters", "bookings": "Phone orders",
            },
            role_names={"helper": "Helper / Delivery"},
            first_location_label="Main shop",
        ),
        IndustryTemplate(
            key="bakery",
            label="Bakery & Sweets",
            description="Counter billing, the day's baking list, cake and festival orders, food-safety checks.",
            available=True,
            modules=("tables", "inventory", "floor", "marketing", "loyalty", "store", "growth", "receipt_ads"),
            roles=(*_COMMON_ROLES, "cashier", "kitchen", "inventory_keeper"),
            vocabulary={
                "customer": "Customer", "customers": "Customers", "catalog": "Menu", "item": "Item",
                "resource": "Table", "resources": "Tables", "bookings": "Cake orders",
            },
            role_names={"kitchen": "Baker"},
            first_location_label="Main shop",
        ),
        IndustryTemplate(
            key="boutique",
            label="Clothing / Boutique",
            description="Sizes and colours, alterations, trial rooms and season-sale offers.",
            available=True,
            modules=("inventory", "floor", "marketing", "loyalty", "store", "growth", "receipt_ads"),
            roles=(*_COMMON_ROLES, "cashier", "service_staff", "inventory_keeper"),
            vocabulary={
                "customer": "Customer", "customers": "Customers", "catalog": "Products & alterations",
                "item": "Product", "resource": "Trial room", "resources": "Trial rooms", "bookings": "Fittings",
            },
            role_names={"service_staff": "Tailor"},
            first_location_label="Main store",
        ),
        IndustryTemplate(
            key="gym",
            label="Gym / Fitness studio",
            description="Monthly and quarterly plans, personal training, day passes and offers to bring members back.",
            available=True,
            # Plans are sold as items; renewals come from marketing and win-back offers (no expiry tracking yet).
            modules=("inventory", "floor", "marketing", "loyalty", "receipt_ads"),
            roles=(*_COMMON_ROLES, "front_desk", "cashier", "service_staff"),
            vocabulary={
                "customer": "Member", "customers": "Members", "catalog": "Plans & services", "item": "Plan",
                "resource": "Machine", "resources": "Studio & machines", "bookings": "Sessions",
            },
            role_names={"service_staff": "Trainer"},
            first_location_label="Main branch",
        ),
        IndustryTemplate(
            key="services",
            label="Service business",
            description="Enquiries, quotes, on-site jobs and maintenance contracts.",
            available=False,
            modules=("leads", "jobs", "marketing", "loyalty", "growth"),
            roles=(*_COMMON_ROLES, "front_desk", "service_staff", "sales_executive"),
            vocabulary={"customer": "Customer", "customers": "Customers", "catalog": "Services", "item": "Service"},
        ),
        IndustryTemplate(
            key="custom",
            # Read as "a Small business in India" where the owner's own words are not used.
            label="Small business",
            description="Something else? Pick the tools you need.",
            available=True,
            # What most shops use; the owner picks their own at sign-up.
            modules=("inventory", "marketing", "loyalty"),
            roles=(*_COMMON_ROLES, "front_desk", "cashier", "service_staff", "inventory_keeper"),
        ),
    ]
}
CUSTOM = "custom"

DEFAULT_VOCABULARY = {
    "customer": "Customer", "customers": "Customers", "catalog": "Catalogue", "item": "Item",
    "resource": "Resource", "resources": "Resources", "bookings": "Bookings",
}


def vocabulary_for(tenant) -> dict:
    tpl = TEMPLATES.get(tenant.template)
    return {**DEFAULT_VOCABULARY, **(tpl.vocabulary if tpl else {}), **(tenant.vocabulary or {})}


def singular(word: str) -> str:
    """A best-effort English singular (Seats -> Seat, Classes -> Class, Spa rooms -> Spa room). Words in other
    scripts, phrases like "Chairs & rooms" and words that are not plural stay as they are."""
    head, _, last = word.strip().rpartition(" ")
    low = last.lower()
    if (not last.isascii() or not last.isalpha() or len(last) < 3 or any(c in head for c in "&/,")
            or " and " in f" {head.lower()} " or not low.endswith("s") or low.endswith(("ss", "us", "is"))):
        return word.strip()
    if low.endswith("ies") and len(last) > 4:
        last = last[:-3] + ("Y" if last[-3:].isupper() else "y")
    elif low.endswith(("sses", "shes", "ches", "xes", "zzes")):
        last = last[:-2]
    else:
        last = last[:-1]
    return f"{head} {last}" if head else last


def own_words(words: dict) -> dict:
    """The owner's words from sign-up (plurals: customers, items, catalog, resources) as vocabulary keys."""
    clean = {k: (words.get(k) or "").strip() for k in ("customers", "items", "catalog", "resources")}
    vocab = {}
    if clean["customers"]:
        vocab.update(customers=clean["customers"], customer=singular(clean["customers"]))
    if clean["items"]:
        vocab["item"] = singular(clean["items"])
    if clean["catalog"]:
        vocab["catalog"] = clean["catalog"]
    if clean["resources"]:
        vocab.update(resources=clean["resources"], resource=singular(clean["resources"]))
    return vocab
