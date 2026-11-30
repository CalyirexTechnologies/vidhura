"""Shared pieces of the restaurant demo (`seed_restaurant`, `demo_live`). Dev only; every person and number is made up.

Nothing here may ever send a message. Both commands run inside `no_messages()`, which switches WhatsApp, MSG91 and
SMTP off in this process (and makes their clients refuse outright), and bills are never given an email address.
Every sale goes through `sales.services.checkout`, so stock, loyalty points, kitchen tickets and the audit log follow
exactly as they would at a real counter.
"""

import random
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from core.context import tenant_context

DEMO_BUSINESS = "Morning Mist Café"
KEEP_TABLES = ("Table 1", "Table 3")  # the presenter uses these live: the demo never touches them

# ---- 1. nothing leaves this process --------------------------------------------------------------------------------


class SendingRefused(RuntimeError):
    pass


def _refuse(*args, **kwargs):
    raise SendingRefused("Demo commands never send WhatsApp, SMS or email.")


@contextmanager
def no_messages():
    """WhatsApp off, MSG91 in dev mode with no key, email preview-only; the clients refuse if reached anyway."""
    from django.core import mail
    from django.core.mail import EmailMessage

    from messaging import providers, wpp

    names = ("WHATSAPP", "MESSAGING", "EMAIL_HOST", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD", "EMAIL_BACKEND")
    saved = {n: getattr(settings, n) for n in names}
    patched = [(wpp, "_call"), (wpp, "send_text"), (providers.Msg91, "whatsapp_template"), (providers.Msg91, "sms"),
               (providers.Msg91, "sms_dlt"), (EmailMessage, "send"), (mail, "send_mail")]
    originals = [(obj, attr, getattr(obj, attr)) for obj, attr in patched if hasattr(obj, attr)]
    settings.WHATSAPP = {**settings.WHATSAPP, "PROVIDER": "off", "BRIDGE_URL": "", "BRIDGE_TOKEN": ""}
    blank = {k: "" for k, v in settings.MESSAGING.items() if k.startswith("MSG91_") and isinstance(v, str)}
    settings.MESSAGING = {**settings.MESSAGING, **blank, "MODE": "dev"}
    settings.EMAIL_HOST = settings.EMAIL_HOST_USER = settings.EMAIL_HOST_PASSWORD = ""
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    for obj, attr, _ in originals:
        setattr(obj, attr, _refuse)
    try:
        yield
    finally:
        for obj, attr, original in originals:
            setattr(obj, attr, original)
        for n, v in saved.items():
            setattr(settings, n, v)


@contextmanager
def no_ad_views():
    """Back-dated bills were never printed today, so they don't count as views of today's bill ads."""
    from ads import services as ads

    original = ads.count_view
    ads.count_view = lambda *a, **k: None
    try:
        yield
    finally:
        ads.count_view = original


# ---- 2. the menu ---------------------------------------------------------------------------------------------------

# (name, position, colour). Coffee & tea and Desserts already exist and are kept.
CATEGORIES = [("Breakfast", 0, "#ca8a04"), ("South Indian", 1, "#b45309"), ("Sandwiches & burgers", 2, "#c2410c"),
              ("Rice bowls & mains", 3, "#9a3412"), ("Coffee & tea", 4, "#7c4a1e"), ("Coolers & shakes", 5, "#0e7490"),
              ("Bakes", 6, "#a16207"), ("Desserts", 7, "#be185d")]

# Existing starter items move into the new sections (only while they are still in the old one).
MOVES = {"Masala dosa": ("Food", "South Indian"), "Idli vada": ("Food", "South Indian"),
         "Paneer sandwich": ("Food", "Sandwiches & burgers"), "Veg puff": ("Food", "Bakes"),
         "Cold coffee": ("Coffee & tea", "Coolers & shakes")}

# Stock: name -> (unit, group, cost per unit in paise, supplier, pack size, pack name, shelf life days, GST % on purchase)
METRO, NANDINI, KRISHNA, POULTRY = "Metro Cash & Carry", "Nandini Milk Parlour", "Krishna Vegetables", "Lakshmi Poultry & Eggs"
STOCK = {
    "Sona masoori rice": ("kg", "Dry goods", 6200, METRO, 25, "25 kg bag", None, 0),
    "Basmati rice": ("kg", "Dry goods", 13000, METRO, 5, "5 kg bag", None, 5),
    "Toor dal": ("kg", "Dry goods", 16000, METRO, 1, "1 kg pack", None, 0),
    "Bombay rava": ("kg", "Dry goods", 5500, METRO, 1, "1 kg pack", None, 5),
    "Poha": ("kg", "Dry goods", 7000, METRO, 1, "1 kg pack", None, 5),
    "Wheat atta": ("kg", "Dry goods", 4800, METRO, 5, "5 kg bag", None, 5),
    "Maida": ("kg", "Dry goods", 4500, METRO, 1, "1 kg pack", None, 5),
    "Sunflower oil": ("l", "Dry goods", 16000, METRO, 1, "1 L pouch", None, 5),
    "Peanuts": ("kg", "Dry goods", 14000, METRO, 1, "1 kg pack", None, 5),
    "Masala mix": ("kg", "Dry goods", 50000, METRO, 0.5, "500 g pack", None, 5),
    "Mango pulp": ("kg", "Dry goods", 18000, METRO, 0.85, "850 g tin", 365, 12),
    "Chocolate biscuits": ("kg", "Dry goods", 40000, METRO, 0.5, "500 g pack", 180, 18),
    "Chocolate chips": ("kg", "Dry goods", 60000, METRO, 1, "1 kg pack", 270, 18),
    "Walnuts": ("kg", "Dry goods", 120000, METRO, 0.5, "500 g pack", 180, 5),
    "Peach iced tea syrup": ("l", "Dry goods", 45000, METRO, 0.75, "750 ml bottle", 365, 18),
    "Soda": ("l", "Dry goods", 4000, METRO, 0.75, "750 ml bottle", 180, 18),
    "Ghee": ("kg", "Dairy", 65000, NANDINI, 1, "1 kg tin", 180, 12),
    "Curd": ("kg", "Dairy", 7000, NANDINI, 1, "1 kg tub", 4, 0),
    "Fresh cream": ("l", "Dairy", 24000, NANDINI, 1, "1 L pack", 7, 5),
    "Cheese slices": ("pc", "Dairy", 1200, METRO, 20, "pack of 20", 60, 12),
    "Mascarpone": ("kg", "Dairy", 90000, METRO, 0.5, "500 g tub", 21, 12),
    "Vanilla ice cream": ("l", "Frozen", 28000, METRO, 4, "4 L tub", 90, 18),
    "Croissants (frozen)": ("pc", "Frozen", 5500, METRO, 12, "box of 12", 60, 5),
    "Burger buns": ("pc", "Fresh", 1000, METRO, 6, "pack of 6", 4, 5),
    "Eggs": ("pc", "Fresh", 700, POULTRY, 30, "tray of 30", 14, 0),
    "Chicken": ("kg", "Fresh", 30000, POULTRY, 1, "1 kg boneless", 2, 0),
    "Mixed vegetables": ("kg", "Fresh", 6000, KRISHNA, 5, "5 kg crate", 4, 0),
    "Tomato": ("kg", "Fresh", 4000, KRISHNA, 5, "5 kg crate", 7, 0),
    "Lemons": ("pc", "Fresh", 400, KRISHNA, 50, "bag of 50", 14, 0),
    "Ginger": ("kg", "Fresh", 12000, KRISHNA, 1, "1 kg", 21, 0),
    "Avocado": ("pc", "Fresh", 9000, KRISHNA, 6, "box of 6", 5, 0),
    "Coconut": ("pc", "Fresh", 3500, KRISHNA, 10, "10 coconuts", 10, 0),
    "Banana": ("kg", "Fresh", 6000, KRISHNA, 1, "1 kg", 4, 0),
}

# Menu items: (category, name, price ₹, recipe, how often ordered, meals, role, variants [(name, price ₹, recipe)])
# Meals: B breakfast (before 11), L lunch (11-15), T tea time (15-18), D dinner (18 on). Role: main, drink, dessert.
NEW_ITEMS = [
    ("Breakfast", "Poha", 70, {"Poha": .08, "Onion": .03, "Peanuts": .015, "Sunflower oil": .015, "Lemons": .25,
                               "Masala mix": .002}, 2, "B", "main", []),
    ("Breakfast", "Upma", 80, {"Bombay rava": .08, "Mixed vegetables": .06, "Onion": .02, "Sunflower oil": .01,
                               "Ghee": .01}, 1, "B", "main", []),
    ("Breakfast", "Aloo paratha with curd", 140, {"Wheat atta": .1, "Potato": .12, "Butter": .015, "Curd": .08,
                                                  "Masala mix": .003}, 6, "B", "main", []),
    ("Breakfast", "Masala omelette toast", 130, {"Eggs": 2, "Onion": .03, "Tomato": .02, "Bread": 2, "Butter": .01},
     2, "B", "main", []),
    ("Breakfast", "Avocado toast", 280, {"Avocado": 1, "Bread": 2, "Butter": .01, "Lemons": .25, "Cheese slices": 1},
     1, "B", "main", []),
    ("South Indian", "Plain dosa", 80, {"Dosa batter": .16, "Ghee": .005, "Coconut": .1, "Toor dal": .015},
     10, "BLT", "main", []),
    ("South Indian", "Mysore masala dosa", 130, {"Dosa batter": .18, "Potato": .12, "Onion": .04, "Butter": .015,
                                                 "Masala mix": .004, "Coconut": .1}, 12, "BLTD", "main", []),
    ("South Indian", "Rava idli", 80, {"Bombay rava": .08, "Curd": .04, "Ghee": .008, "Coconut": .1,
                                       "Toor dal": .015}, 1, "B", "main", []),
    ("South Indian", "Medu vada", 70, {"Dosa batter": .1, "Sunflower oil": .03, "Coconut": .1}, 2, "BT", "main", []),
    ("Sandwiches & burgers", "Veg club sandwich", 190, {"Bread": 3, "Cheese slices": 1, "Mixed vegetables": .06,
                                                        "Butter": .015, "Tomato": .03, "Potato": .05,
                                                        "Takeaway boxes": .3}, 9, "LTD", "main", []),
    ("Sandwiches & burgers", "Bombay masala toast", 120, {"Bread": 2, "Potato": .1, "Onion": .02, "Tomato": .02,
                                                          "Butter": .015, "Masala mix": .002}, 1.5, "BLT", "main", []),
    ("Sandwiches & burgers", "Classic veg burger", 180, {"Burger buns": 1, "Potato": .1, "Mixed vegetables": .05,
                                                         "Cheese slices": 1, "Butter": .01, "Sunflower oil": .02,
                                                         "Tomato": .02, "Onion": .02}, 2, "LTD", "main", []),
    ("Sandwiches & burgers", "Crispy chicken burger", 260, {"Burger buns": 1, "Chicken": .12, "Maida": .03,
                                                            "Sunflower oil": .04, "Cheese slices": 1, "Tomato": .02,
                                                            "Onion": .02, "Eggs": .5}, 4, "LTD", "main", []),
    ("Rice bowls & mains", "Bisi bele bath", 140, {"Sona masoori rice": .08, "Toor dal": .04, "Mixed vegetables": .06,
                                                   "Ghee": .01, "Masala mix": .006, "Peanuts": .01}, 6, "LD", "main", []),
    ("Rice bowls & mains", "Curd rice", 100, {"Sona masoori rice": .08, "Curd": .15, "Sunflower oil": .005,
                                              "Ginger": .005}, 1.5, "LD", "main", []),
    ("Rice bowls & mains", "Paneer butter masala bowl", 260, {"Basmati rice": .1, "Paneer": .1, "Butter": .02,
                                                              "Fresh cream": .03, "Tomato": .08, "Onion": .04,
                                                              "Masala mix": .006}, 3, "LD", "main", []),
    ("Rice bowls & mains", "Chicken biryani bowl", 320, {"Basmati rice": .15, "Chicken": .18, "Onion": .08,
                                                         "Curd": .05, "Ghee": .02, "Masala mix": .01},
     9, "LD", "main", []),
    ("Rice bowls & mains", "Ghee rice & dal", 180, {"Basmati rice": .12, "Ghee": .02, "Toor dal": .06, "Onion": .02,
                                                    "Tomato": .03, "Masala mix": .004}, 1, "LD", "main", []),
    ("Coffee & tea", "Americano", 130, {"Coffee powder": .016, "Paper cups": .3, "Sugar": .005}, 1.5, "BLTD", "drink", []),
    ("Coffee & tea", "Café latte", 160, {}, 14, "BLTD", "drink", [
        ("Regular", 160, {"Milk": .2, "Coffee powder": .016, "Paper cups": .3}),
        ("Large", 190, {"Milk": .28, "Coffee powder": .022, "Paper cups": .3})]),
    ("Coffee & tea", "Ginger lemon tea", 60, {"Tea leaves": .004, "Ginger": .005, "Lemons": .25, "Sugar": .012,
                                              "Paper cups": .3}, 1.5, "BLTD", "drink", []),
    ("Coolers & shakes", "Fresh lime soda", 80, {}, 6, "LTD", "drink", [
        ("Sweet", 80, {"Lemons": 1.5, "Soda": .25, "Sugar": .02}), ("Salted", 80, {"Lemons": 1.5, "Soda": .25})]),
    ("Coolers & shakes", "Mango lassi", 140, {"Curd": .2, "Mango pulp": .08, "Sugar": .02}, 3, "LTD", "drink", []),
    ("Coolers & shakes", "Chocolate cookie shake", 210, {"Milk": .25, "Vanilla ice cream": .1,
                                                         "Chocolate biscuits": .05, "Sugar": .015}, 1.5, "LTD", "drink", []),
    ("Coolers & shakes", "Iced peach tea", 150, {"Peach iced tea syrup": .04, "Lemons": .25, "Tea leaves": .003,
                                                 "Sugar": .01}, 1, "LTD", "drink", []),
    ("Bakes", "Butter croissant", 120, {"Croissants (frozen)": 1, "Butter": .01}, 2, "BT", "main", []),
    ("Bakes", "Banana walnut cake", 130, {"Maida": .04, "Banana": .05, "Walnuts": .01, "Butter": .02, "Sugar": .03,
                                          "Eggs": .5}, 1.5, "TD", "dessert", []),
    ("Bakes", "Chocolate chip cookie", 80, {"Maida": .03, "Butter": .015, "Sugar": .015, "Chocolate chips": .015},
     1.5, "TD", "dessert", []),
    ("Desserts", "Tiramisu jar", 240, {"Mascarpone": .07, "Coffee powder": .006, "Fresh cream": .03, "Sugar": .02,
                                       "Cocoa and flour mix": .02}, 1.5, "LTD", "dessert", []),
    ("Desserts", "Sizzling brownie", 260, {"Cocoa and flour mix": .08, "Butter": .02, "Sugar": .02,
                                           "Vanilla ice cream": .08, "Fresh cream": .02}, 1.5, "LTD", "dessert", []),
]

# How the starter items sell alongside the new ones: (how often, meals, role).
STARTER_ITEMS = {"Filter coffee": (2.4, "BLTD", "drink"), "Masala chai": (1.6, "BLTD", "drink"),
                 "Cappuccino": (1.2, "BLTD", "drink"), "Cold coffee": (1.2, "LTD", "drink"),
                 "Masala dosa": (2, "BLTD", "main"), "Idli vada": (1.6, "B", "main"),
                 "Paneer sandwich": (1, "LTD", "main"), "Veg puff": (1, "BT", "main"),
                 "Chocolate brownie": (0.8, "LTD", "dessert"), "Gulab jamun": (0.4, "LD", "dessert")}

# Add-on groups: (name, min, max, [(modifier, price ₹, cost paise)], items)
MODIFIER_GROUPS = [
    ("Dosa extras", 0, 2, [("Ghee roast", 20, 650), ("Cheese", 30, 1200), ("Extra chutney", 0, 350)],
     ["Masala dosa", "Plain dosa", "Mysore masala dosa"]),
    ("Spice level", 0, 1, [("Mild", 0, 0), ("Medium", 0, 0), ("Spicy", 0, 0)],
     ["Chicken biryani bowl", "Paneer butter masala bowl", "Bisi bele bath"]),
]
EXTRA_LINKS = {"Milk": ["Café latte"], "Extras": ["Café latte", "Americano"]}
MODIFIER_COSTS = {"Oat milk": 1800, "Extra shot": 650, "Whipped cream": 900}  # filled in only where missing

FIRST = ["Aditi", "Bharath", "Chaitra", "Darshan", "Esha", "Gautam", "Ira", "Jayant", "Keerthi", "Lohith", "Mallika",
         "Naveen", "Pallavi", "Rakesh", "Shreya", "Tejas", "Usha", "Vinay"]
LAST = ["Acharya", "Bhat", "Desai", "Hegde", "Kamath", "Murthy", "Pai", "Prabhu", "Rao", "Shenoy"]


def new_item_names() -> set[str]:
    return {name for _, name, *_ in NEW_ITEMS}


# ---- 3. people, places, time ---------------------------------------------------------------------------------------

def local(day, hh, mm=0):
    return timezone.make_aware(datetime.combine(day, time(hh, mm)), timezone.get_current_timezone())


def day_bounds(day):
    start = local(day, 0)
    return start, start + timedelta(days=1)


def as_member(m):
    """Act as one team member: the audit log and 'who billed' follow them."""
    return tenant_context(m.tenant_id, m.user_id, m.id)


def find_business(name: str | None):
    from tenancy.models import Tenant

    qs = Tenant.objects.using("platform")
    found = qs.filter(name=name or DEMO_BUSINESS).first() or (qs.filter(id=name).first() if _is_uuid(name) else None)
    if found is None and _is_uuid(name):  # by id, as the business itself (tests run on one connection)
        with tenant_context(name):
            found = Tenant.objects.filter(id=name).first()
    if found is None:
        raise ValueError(f"No business called {name or DEMO_BUSINESS!r}. Nothing was created.")
    return found


def _is_uuid(value) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
        return True
    except (TypeError, ValueError):
        return False


class Cast:
    """Who is who at the café: the owner (for permissions only), waiters, the cashier and the cook."""

    def __init__(self):
        from access.policy import effective_permissions
        from tenancy.models import Location, Membership
        from tenancy.services import enabled_modules

        self.location = Location.objects.filter(is_active=True).order_by("created_at").first()
        owners = Membership.objects.select_related("role", "user").filter(role__key="owner", status="active")
        self.owner = owners.order_by("created_at").first()
        self.perms = effective_permissions(self.owner.role.permissions, enabled_modules())
        here = (Membership.objects.select_related("role", "user").filter(status="active")
                .exclude(role__key__in=["owner", "accountant", "viewer"]).order_by("created_at"))
        here = [m for m in here if m.all_locations or m.location_links.filter(location=self.location).exists()]
        by_role = lambda *keys: [m for m in here if m.role.key in keys]  # noqa: E731
        self.waiters = by_role("server") + by_role("cashier") or by_role("location_manager") or here or [self.owner]
        self.cashier = (by_role("cashier") or by_role("location_manager") or self.waiters)[0]
        self.cook = (by_role("kitchen") or [self.cashier])[0]
        self.staff = here
        self.members = {m.id for m in here} | {self.owner.id}

    def waiter(self, rnd):
        weights = [3 if m.role.key == "server" else 2 for m in self.waiters]
        return rnd.choices(self.waiters, weights=weights)[0]


def human_order_ids() -> set[str]:
    """Bills a real person touched through the app (an audit entry made during a web request)."""
    from audit.models import AuditLog

    return set(AuditLog.objects.filter(entity_type="sales.order").exclude(request_id="")
               .values_list("entity_id", flat=True).distinct())


def touched_by_person(entity_ids, since) -> bool:
    from audit.models import AuditLog

    ids = [str(i) for i in entity_ids if i]
    return bool(ids) and AuditLog.objects.filter(entity_id__in=ids, created_at__gte=since).exclude(
        request_id="").exists()


def real_number(phone: str) -> bool:
    """A real person's number (the owner's, set as OTP_SMS_NUMBERS in .env): demo data never uses it."""
    digits = "".join(ch for ch in phone or "" if ch.isdigit())[-10:]
    return bool(digits) and any(digits == "".join(ch for ch in n if ch.isdigit())[-10:]
                                for n in settings.OTP.get("SMS_NUMBERS") or ())


def demo_customers(rnd, count: int = 0):
    """Regulars who already come in, plus `count` new fictional faces (+9198... numbers)."""
    from customers import services as customer_services
    from customers.models import Customer

    regulars = [c for c in Customer.objects.filter(visits__gt=0).order_by("-visits")[:60]
                if not real_number(c.phone) and "qa test" not in c.name.lower()
                and not c.name.lower().startswith("test ")]  # test leftovers stay out of new bills
    fresh = []
    for _ in range(count):
        phone = f"+91987{rnd.randint(1_000_000, 9_999_999)}"
        if real_number(phone):
            continue
        fresh.append(customer_services.find_or_create(phone, f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                                                      opt_in=rnd.random() < 0.7))
    return regulars, fresh


# ---- 4. what a party orders ----------------------------------------------------------------------------------------

def meal(hour: int) -> str:
    return "B" if hour < 11 else "L" if hour < 15 else "T" if hour < 18 else "D"


class Menu:
    """The active menu with how often each dish sells, which meals it belongs to and its add-ons."""

    def __init__(self, now=None):
        from catalog.models import Item

        now = timezone.localtime(now) if now else None
        spec = {name: (w, meals, role) for _, name, _, _, w, meals, role, _ in NEW_ITEMS}
        spec.update(STARTER_ITEMS)
        self.items = []
        for item in Item.objects.filter(is_active=True, is_combo=False, is_open_price=False).prefetch_related(
                "variants", "modifier_links__group__modifiers"):
            if item.name.lower().startswith(("qa ", "test ")):
                continue
            if now and item.sold_out_on == now.date():
                continue
            if now and item.available_from and item.available_until and not (
                    item.available_from <= now.time() <= item.available_until):
                continue
            weight, meals, role = spec.get(item.name, (1, "BLTD", "main"))
            self.items.append((item, weight, meals, role))

    def pick(self, rnd, role: str, hour: int):
        m = meal(hour)
        pool = [(i, w) for i, w, meals, r in self.items if r == role and m in meals]
        if not pool:
            pool = [(i, w) for i, w, _, r in self.items if r == role] or [(i, w) for i, w, _, _ in self.items]
        items, weights = zip(*pool, strict=True)
        return rnd.choices(items, weights=weights)[0]

    def line(self, rnd, item) -> dict:
        variants = [v for v in item.variants.all() if v.is_active]
        line = {"item": str(item.id), "qty": 1}
        if variants:
            line["variant"] = str((variants[0] if rnd.random() < 0.7 else rnd.choice(variants)).id)
        mods = []
        for link in item.modifier_links.all():
            group = link.group
            options = [m for m in group.modifiers.all() if m.is_active]
            if not group.is_active or not options:
                continue
            if group.min_select:  # a required choice: mostly the first (house) option
                mods.append(options[0] if rnd.random() < 0.85 else rnd.choice(options))
            elif any(m.price_delta_paise for m in options) and rnd.random() < 0.1:  # now and then a paid add-on
                mods.append(rnd.choice([m for m in options if m.price_delta_paise]))
        if mods:
            line["modifiers"] = sorted({str(m.id) for m in mods})
        return line

    def party(self, rnd, covers: int, hour: int, takeaway: bool = False) -> list[dict]:
        m = meal(hour)
        chosen = []
        if takeaway:
            chosen.append(self.pick(rnd, "drink", hour))
            if rnd.random() < 0.55:
                chosen.append(self.pick(rnd, "main", hour))
        else:
            eat = {"B": .85, "L": .9, "T": .5, "D": .85}[m]
            drink = {"B": .9, "L": .6, "T": .95, "D": .6}[m]
            for _ in range(covers):
                if rnd.random() < eat:
                    chosen.append(self.pick(rnd, "main", hour))
                if rnd.random() < drink:
                    chosen.append(self.pick(rnd, "drink", hour))
            if m != "B" and rnd.random() < (0.15 if m == "T" else 0.25):
                chosen.append(self.pick(rnd, "dessert", hour))
            if not chosen:
                chosen.append(self.pick(rnd, "drink", hour))
        lines: dict[str, dict] = {}
        for item in chosen:
            line = self.line(rnd, item)
            key = f"{line['item']}|{line.get('variant')}|{','.join(line.get('modifiers', []))}"
            if key in lines:
                lines[key]["qty"] += 1
            else:
                lines[key] = line
        return list(lines.values())


def pay_method(rnd) -> str:
    roll = rnd.random()
    return "upi" if roll < 0.55 else "cash" if roll < 0.8 else "card"


def tendered(total: int, rnd) -> int:
    """What a customer hands over in cash: the bill, or the next ₹50 / ₹100 / ₹500 note up."""
    step = rnd.choice([5000, 10000, 10000, 50000])
    return max(total, -(-total // step) * step)


# ---- 5. tables -----------------------------------------------------------------------------------------------------

def dining_tables(location):
    from resources.models import Resource

    return list(Resource.objects.select_related("floor").filter(location=location, kind="table", is_active=True)
                .order_by("position", "name"))


def is_terrace(table) -> bool:
    return "terrace" in table.name.lower() or bool(table.floor_id and "terrace" in table.floor.name.lower())


def table_weight(table, hour: int, covers: int) -> float:
    if covers > table.capacity and table.capacity < 4:
        return 0
    if is_terrace(table):
        return 3.0 if hour >= 17 else 0.7  # the terrace fills up in the evening
    return 1.0


class Occupancy:
    """Which tables were busy when, on one day: a party sits from `start` to `end` plus a few minutes to clean."""

    def __init__(self):
        self.busy: dict = {}

    def add(self, table_id, start, end):
        self.busy.setdefault(table_id, []).append((start, end + timedelta(minutes=6)))

    def free(self, table_id, start, end) -> bool:
        return all(end <= s or start >= e for s, e in self.busy.get(table_id, []))

    def choose(self, rnd, tables, start, end, hour, covers):
        options = [(t, table_weight(t, hour, covers)) for t in tables if self.free(t.id, start, end)]
        options = [(t, w) for t, w in options if w > 0]
        if not options:
            return None
        tables_, weights = zip(*options, strict=True)
        return rnd.choices(tables_, weights=weights)[0]


def dwell_minutes(rnd, covers: int, hour: int, table=None) -> int:
    base = rnd.randint(30, 45) if meal(hour) in "BT" else rnd.randint(40, 65)
    if table is not None and is_terrace(table) and meal(hour) == "T":
        base = rnd.randint(25, 40)
    return base + (10 if covers >= 3 else 0)


# ---- 6. ringing up a bill ------------------------------------------------------------------------------------------

def ring_up(cast, *, member, lines, mode, covers, customer=None, method="upi", redeem=0, hold=False, table=None,
            when=None, opened=None, rnd=None):
    """One bill through the real checkout. With `when`, it is a past bill: paid then, its table already free.

    Past bills are paid by UPI or card at checkout and switched to cash afterwards when they were cash, so the
    drawer that is open today never sees yesterday's cash; that cash goes into that day's counted drawer instead.
    """
    from customers import services as customer_services
    from inventory.models import Movement
    from loyalty.models import Entry
    from sales import services as sales
    from sales.models import CashShift, Order, Payment

    rnd = rnd or random.Random()
    assert customer is None or not real_number(customer.phone)
    with as_member(member):
        cart = sales.price_cart(cast.location, lines, perms=cast.perms, redeem_points=redeem, customer=customer)
        total = cart.totals.total_paise
        live_method = method if when is None or method != "cash" else "upi"
        payment = {"method": live_method, "amount_paise": total}
        if when is None and method == "cash":
            payment["tendered_paise"] = tendered(total, rnd)
        order = sales.checkout(
            location=cast.location, raw_lines=lines, membership=member, perms=cast.perms,
            payments=[] if hold else [payment], hold=hold, resource=table if when is None else None,
            mode=mode if when is None else Order.Mode.DINE_IN, covers=covers, redeem_points=0 if hold else redeem,
            customer_phone=customer.phone if customer else "", customer_name=customer.name if customer else "")
    if when is None:
        return order
    # A past bill: put it at its time.
    day_start, day_end = day_bounds(timezone.localtime(when).date())
    shift = CashShift.objects.filter(location=cast.location, status="closed", created_at__gte=day_start,
                                     created_at__lt=day_end).first() if method == "cash" else None
    Order.objects.filter(id=order.id).update(created_at=opened or when, paid_at=when, mode=mode, resource=table,
                                             token=None, shift=shift, updated_at=when)
    pay = {"created_at": when, "updated_at": when, "method": method, "shift": shift}
    if method == "cash":
        pay["tendered_paise"] = tendered(total, rnd)
    Payment.objects.filter(order=order).update(**pay)
    Movement.objects.filter(order=order).update(at=when, created_at=when, updated_at=when)
    Entry.objects.filter(order=order).update(created_at=when, updated_at=when)
    if shift is not None:  # the day's drawer was counted with this cash in it
        from sales.services import shift_figures

        diff = (shift.counted_paise or 0) - (shift.expected_paise or 0)
        expected = shift_figures(shift)["expected_paise"]
        CashShift.objects.filter(id=shift.id).update(expected_paise=expected, counted_paise=expected + diff)
    if customer is not None:
        customer_services.recalc(customer)
    return order


def order_lines(order) -> list[dict]:
    """A held bill's lines as checkout takes them (to settle it unchanged)."""
    out = []
    for li in order.lines.all():
        if not li.item_id:
            continue
        line = {"item": str(li.item_id), "qty": str(li.qty), "note": li.note}
        if li.variant_id:
            line["variant"] = str(li.variant_id)
        mods = [m["id"] for m in (li.extras or {}).get("modifiers", [])]
        if mods:
            line["modifiers"] = mods
        out.append(line)
    return out


# ---- 7. the floor at the start of a day ----------------------------------------------------------------------------

def tidy_floor(cast, *, keep=KEEP_TABLES, log=print, stale_hours: int = 6) -> int:
    """Yesterday's parties have gone home: their held bills are settled (at the time they would have paid), their
    tables cleaned. Bills a real person made, tables they touched in the last 30 minutes and the kept tables are left
    alone. "Stale" means from before today, or more than `stale_hours` old."""
    from resources.models import Resource
    from resources.services import transition
    from sales.models import KitchenTicket, Order

    now = timezone.now()
    cutoff = max(now - timedelta(hours=stale_hours), day_bounds(timezone.localdate())[0])  # yesterday, or long ago
    people = human_order_ids()
    done, settled = 0, set()
    for order in Order.objects.filter(location=cast.location, status="open", created_at__lt=cutoff).select_related(
            "resource").prefetch_related("lines"):
        table = order.resource
        if str(order.id) in people or (table and table.name in keep):
            continue
        lines = order_lines(order)
        if not lines:
            continue
        rnd = random.Random(f"tidy-{order.id}")
        when = min(order.created_at + timedelta(minutes=rnd.randint(40, 70)), now - timedelta(minutes=1))
        member = next((m for m in cast.waiters if m.id == order.created_by_id), cast.waiter(rnd))
        try:
            with as_member(member):
                from sales import services as sales

                total = sales.price_cart(cast.location, lines, perms=cast.perms,
                                         already_on_bill=frozenset(li["item"] for li in lines)).totals.total_paise
                method = rnd.choice(["upi", "upi", "card"])
                sales.checkout(location=cast.location, raw_lines=lines, membership=member, perms=cast.perms,
                               order=order, payments=[{"method": method, "amount_paise": total}], resource=table,
                               mode=order.mode, channel=order.channel, covers=order.covers,
                               customer_phone=order.customer_phone, customer_name=order.customer_name)
        except Exception as exc:  # noqa: BLE001 - one odd bill must not stop the morning
            log(f"  left {table.name if table else 'a held bill'} as it was ({exc})")
            continue
        from inventory.models import Movement
        from loyalty.models import Entry
        from sales.models import Payment

        Order.objects.filter(id=order.id).update(paid_at=when, updated_at=when)
        Payment.objects.filter(order=order).update(created_at=when, updated_at=when)
        Movement.objects.filter(order=order).update(at=when)
        Entry.objects.filter(order=order).update(created_at=when, updated_at=when)
        KitchenTicket.objects.filter(order=order).exclude(status__in=["served", "cancelled"]).update(
            status="served", served_at=when, ready_at=when)
        log(f"  {table.name if table else 'held bill'}: yesterday's bill settled (₹{total / 100:,.0f}, {method})")
        settled.add(order.resource_id)
        done += 1
    # Tables still marked busy or dirty from yesterday were cleaned at closing.
    busy = Resource.objects.filter(location=cast.location, is_active=True,
                                   status__in=["in_use", "needs_cleaning", "cleaning"]).exclude(name__in=keep)
    for table in busy:
        if table.status_since >= cutoff and table.id not in settled:
            continue
        if Order.objects.filter(resource=table, status="open").exists() or touched_by_person(
                [table.id], now - timedelta(minutes=30)):
            continue
        with as_member(cast.cashier):
            if table.status == "in_use":
                transition(table, "needs_cleaning", cast.cashier, cast.perms)
            transition(table, "ready", cast.cashier, cast.perms)  # also closes its cleaning task
        log(f"  {table.name}: cleaned after closing")
        done += 1
    return done


def send_missing_tickets(cast, log=print) -> int:
    """Every held bill with food on it has gone to the kitchen."""
    from sales import services as sales
    from sales.models import Order

    sent = 0
    for order in Order.objects.filter(location=cast.location, status="open", tickets__isnull=True).distinct():
        if not order.lines.exists():
            continue
        member = next((m for m in cast.waiters if m.id == order.created_by_id), cast.waiters[0])
        with as_member(member):
            ticket = sales.send_to_kitchen(order, member)
        log(f"  KOT {ticket.number} sent for {order.resource.name if order.resource_id else 'a held bill'}")
        sent += 1
    return sent


def money(paise: int) -> str:
    return f"₹{Decimal(paise) / 100:,.0f}"
