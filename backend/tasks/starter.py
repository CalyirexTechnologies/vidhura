"""Starter checklists per industry template (spec M27, M26). Installed at sign-up; owners edit freely."""

from datetime import time

# (name, kind, recurrence, due_time, weekdays, items) ; an item is "text" or ("text", "reading label")
CAFE = [
    ("Opening", "opening", "daily", time(8, 0), [], [
        {"text": "Check gas, electrics and water", "critical": True,
         "help": "Smell for gas before lighting anything. Any doubt: keep the gas off and call the manager."},
        {"text": "Record fridge temperature", "reading": "Fridge °C", "min": 1, "max": 4, "critical": True,
         "help": "Read the thermometer inside, middle shelf. Above 4 °C: move dairy to the back-up fridge."},
        {"text": "Record freezer temperature", "reading": "Freezer °C", "min": -22, "max": -15, "critical": True},
        "Start the prep list",
        "Check the POS and printer paper",
        ("Count the opening cash float", "Float ₹"),
        "Clean and set the tables",
        "Check the washrooms",
    ]),
    ("During service", "during", "daily", time(13, 0), [], [
        "Washroom check (every hour)",
        "Refill water and condiments",
        "Use older stock first (first in, first out)",
        "Empty dustbins before they overflow",
    ]),
    ("Closing", "closing", "daily", time(22, 30), [], [
        {"text": "Clean kitchen surfaces and equipment", "photo": True,
         "help": "Photo of the clean counter and stove, from the door."},
        "Separate and dispose of waste",
        "Record leftover stock",
        ("Close the cash drawer", "Cash counted ₹"),
        {"text": "Switch off gas, lights and equipment", "critical": True, "photo": True,
         "help": "Photo of the gas valve in the off position."},
        "Lock up",
    ]),
    ("Weekly deep clean", "periodic", "weekly", time(16, 0), [0], [
        "Deep-clean the hood and exhaust",
        "Clean the grease trap",
        "Pest-control check",
        "Check fire extinguishers",
    ]),
]

SALON = [
    ("Opening", "opening", "daily", time(9, 30), [], [
        "Switch on the steriliser",
        "Check clean towels and linens",
        "Restock consumables at every station",
        "Review today's appointments",
        "Check the washroom and waiting area",
    ]),
    ("Closing", "closing", "daily", time(20, 30), [], [
        ("Sterilise all tools and log the batch", "Batch / method"),
        "Send towels and linens to the laundry",
        "Clean every station and chair",
        "Count colour and polish stock",
        "Switch off equipment and lock up",
    ]),
    ("Weekly deep clean", "periodic", "weekly", time(18, 0), [0], [
        "Deep-clean basins and drains",
        "Disinfect footbaths and nail bowls",
        "Check the first-aid kit",
    ]),
]

RETAIL = [
    ("Opening", "opening", "daily", time(7, 30), [], [
        ("Count the opening cash float", "Float ₹"),
        {"text": "Weighing scale shows zero", "critical": True,
         "help": "Press tare with the pan empty. If it doesn't show 0.000, don't sell loose items until it's fixed."},
        {"text": "Record the dairy fridge temperature", "reading": "Fridge °C", "min": 1, "max": 5, "critical": True,
         "help": "Milk, curd and paneer go bad above 5 °C. Move them to the back of the fridge and call the owner."},
        "Check milk, bread and eggs against the delivery bill",
        "Sweep the front and arrange the shelves",
        "Check the POS, printer and UPI QR",
    ]),
    ("Closing", "closing", "daily", time(21, 30), [], [
        ("Close the cash drawer", "Cash counted ₹"),
        "Check today's udhaar bills are in the app",
        "Note items running low for the supplier",
        "Set aside damaged and expired packs",
        "Cover the loose grain and sugar bins",
        {"text": "Switch off lights, keep the fridge on and lock the shutter", "critical": True},
    ]),
    ("Weekly clean", "periodic", "weekly", time(15, 0), [0], [
        "Dust the shelves and packs",
        "Clean the store room",
        "Clean the fridge inside",
        "Pest-control check (rats, cockroaches, weevils)",
    ]),
]

BAKERY = [
    ("Opening", "opening", "daily", time(6, 30), [], [
        {"text": "Check gas, ovens and electrics", "critical": True,
         "help": "Smell for gas before lighting the oven. Any doubt: keep the gas off and call the owner."},
        {"text": "Record the display chiller temperature", "reading": "Chiller °C", "min": 1, "max": 5,
         "critical": True,
         "help": "Cream cakes and pastries stay in the chiller. Above 5 °C: move them to the back fridge."},
        "Check today's baking list and cake orders",
        "Fill the display case, older items in front",
        "Price tags on every tray",
        ("Count the opening cash float", "Float ₹"),
        "Clean the counter and the display glass",
    ]),
    ("During the day", "during", "daily", time(14, 0), [], [
        "Refill the display case",
        "Covers on every open tray",
        "Wipe the counter and the glass",
        "Use tongs or gloves, never bare hands",
    ]),
    ("Closing", "closing", "daily", time(21, 30), [], [
        {"text": "Count and record unsold items", "help": "Enter them as wastage in Stock, so the profit stays right."},
        "Set aside day-old bread and buns",
        "Cream cakes back in the fridge",
        {"text": "Clean ovens, trays and the work table", "photo": True,
         "help": "Photo of the clean work table, from the door."},
        ("Close the cash drawer", "Cash counted ₹"),
        {"text": "Switch off gas, ovens and lights", "critical": True, "photo": True,
         "help": "Photo of the gas valve in the off position."},
        "Lock up",
    ]),
    ("Weekly deep clean", "periodic", "weekly", time(15, 0), [0], [
        "Deep-clean the ovens and racks",
        "Clean the mixer, moulds and piping tools",
        "Pest-control check",
        "Check fire extinguishers",
    ]),
]

BOUTIQUE = [
    ("Opening", "opening", "daily", time(10, 0), [], [
        ("Count the opening cash float", "Float ₹"),
        "Switch on lights, display lights and AC",
        "Fold and arrange the display tables",
        "Dress the mannequins",
        "Trial rooms clean: mirror, hooks and seat",
        "Check alterations due today",
    ]),
    ("Closing", "closing", "daily", time(21, 0), [], [
        "Put tried clothes back on hangers and shelves",
        ("Close the cash drawer", "Cash counted ₹"),
        "Lock away cash and costly pieces",
        "Switch off lights and AC",
        "Lock up",
    ]),
    ("Weekly tidy", "periodic", "weekly", time(11, 0), [0], [
        "Dust the shelves and racks",
        "Steam-press the display pieces",
        "Check stock by size and note what's short",
        "Check for moths and silverfish",
    ]),
]

GYM = [
    ("Opening", "opening", "daily", time(5, 30), [], [
        "Switch on lights, AC and music",
        {"text": "Treadmill emergency stops work", "critical": True,
         "help": "Pull the safety key on each treadmill. If it doesn't stop, put an 'Out of order' sign on it."},
        "Dumbbells and plates back on the racks",
        "Washrooms and changing rooms clean",
        "Drinking water and towels ready",
        "First-aid kit in place",
    ]),
    ("Floor rounds", "during", "daily", time(18, 0), [], [
        "Re-rack weights left on the floor",
        "Wipe benches and handles",
        "Refill sanitiser sprays and paper towels",
        "Check the washrooms",
    ]),
    ("Closing", "closing", "daily", time(22, 0), [], [
        "Wipe all machines and benches",
        ("Close the cash drawer", "Cash counted ₹"),
        "Mop the floor",
        {"text": "Switch off machines, AC and lights", "critical": True},
        "Lock up",
    ]),
    ("Weekly machine check", "periodic", "weekly", time(14, 0), [0], [
        "Oil the treadmill belts as the maker says",
        "Check cables and pulleys for wear",
        {"text": "Tighten loose bolts on benches and racks", "critical": True},
        "Deep-clean the mats and changing rooms",
    ]),
]

# "Not listed" (a cinema, a pharmacy...): opening and closing that fit any shop; washroom rounds and fire safety
# come from the library below.
CUSTOM = [
    ("Opening", "opening", "daily", time(9, 0), [], [
        ("Count the opening cash float", "Float ₹"),
        "Switch on lights, fans and AC",
        "Sweep and tidy the front",
        "Check the POS, printer and UPI QR",
    ]),
    ("Closing", "closing", "daily", time(21, 0), [], [
        ("Close the cash drawer", "Cash counted ₹"),
        "Check today's bills are all in the app",
        "Note anything running low",
        "Tidy up and take out the rubbish",
        {"text": "Switch off lights and lock up", "critical": True},
    ]),
]

# Cleanup between customers (M26), per resource kind.
CLEANUP = {
    "table": ("Reset the table", ["Clear dishes", "Wipe and sanitise the table", "Reset cutlery and menus"]),
    "chair": ("Clean the chair", ["Sweep hair", "Sanitise tools and the chair", "Fresh towel and cape"]),
    "station": ("Clean the nail station", [
        "Sterilise implements", "Throw away single-use files and buffers", "Disinfect bowls and the table"]),
    "room": ("Reset the room", ["Fresh linens", "Sanitise the table", "Reset oils and towels"]),
}

# Where a template uses a kind differently (a trial room is not a spa room), its own cleanup list.
CLEANUP_FOR = {
    "bakery": {"table": ("Clean the table", ["Clear plates, cups and wrappers", "Wipe and sanitise the table"])},
    "boutique": {"room": ("Tidy the trial room", [
        "Hang or fold the clothes left behind", "Pick up hangers, pins and tags", "Wipe the mirror and seat"])},
    "gym": {
        "station": ("Wipe down the machine", [
            "Spray and wipe the handles, seat and screen", "Wipe sweat off the frame and floor"]),
        "room": ("Reset the studio", [
            "Wipe and stack the mats", "Put weights and bands back", "Mop the floor", "Run the exhaust or open windows"]),
    },
}

# Starter resources at the first location: (kind, name prefix, count, cleanup minutes, capacity)
# A kirana has none: nothing to clean between customers.
RESOURCES = {
    "cafe": [("table", "Table", 6, 3, 4)],
    "salon": [("chair", "Chair", 3, 10, 1), ("station", "Nail station", 1, 15, 1), ("room", "Spa room", 1, 15, 1)],
    "bakery": [("table", "Table", 2, 3, 4)],
    "boutique": [("room", "Trial room", 2, 2, 1)],
    "gym": [("station", "Treadmill", 3, 2, 1), ("station", "Exercise cycle", 2, 2, 1), ("room", "Group studio", 1, 10, 1)],
}

CHECKLISTS = {"cafe": CAFE, "salon": SALON, "retail": RETAIL, "bakery": BAKERY, "boutique": BOUTIQUE, "gym": GYM,
              "custom": CUSTOM}
# Library lists added at sign-up as well, for templates without their own.
FROM_LIBRARY = {"custom": ("washroom_rounds", "fire_safety")}


LIBRARY = {
    "fssai_daily": {"for": ["cafe", "bakery"], "name": "Food safety (FSSAI) daily", "kind": "periodic", "recurrence": "daily", "due": time(11, 0),
                    "about": "The daily hygiene checks a food safety inspector looks for.", "items": [
        {"text": "Staff in clean uniform, caps and gloves", "photo": True},
        {"text": "No one with a fever, cough or open cut handling food", "critical": True},
        {"text": "Hand-wash station has soap, water and paper towels"},
        {"text": "Raw and cooked food stored apart, covered and labelled"},
        {"text": "Cooked food hot-held above 63 °C", "reading": "Hot-hold °C", "min": 63, "critical": True},
        {"text": "Drinking water filter checked", "help": "Look at the indicator; change the cartridge when red."},
        {"text": "No pests, droppings or gaps where pests can enter", "critical": True},
        {"text": "Waste bins covered and emptied"},
    ]},
    "temperatures": {"for": ["cafe", "bakery"], "name": "Fridge & freezer log (3 times a day)", "kind": "during", "recurrence": "daily",
                     "due": time(16, 0), "about": "Morning, afternoon and night readings with safe ranges.", "items": [
        {"text": "Fridge, morning", "reading": "°C", "min": 1, "max": 4, "critical": True},
        {"text": "Freezer, morning", "reading": "°C", "min": -22, "max": -15, "critical": True},
        {"text": "Fridge, afternoon", "reading": "°C", "min": 1, "max": 4, "critical": True},
        {"text": "Freezer, afternoon", "reading": "°C", "min": -22, "max": -15, "critical": True},
        {"text": "Fridge, night", "reading": "°C", "min": 1, "max": 4, "critical": True},
    ]},
    "coffee_machine": {"for": ["cafe"], "name": "Coffee machine care (weekly)", "kind": "periodic", "recurrence": "weekly",
                       "due": time(17, 0), "weekdays": [0], "about": "Keeps the coffee tasting right and the machine alive.",
                       "items": [
        {"text": "Back-flush the group heads with cleaner"},
        {"text": "Soak portafilters and baskets"},
        {"text": "Descale if the water hardness light is on"},
        {"text": "Steam wand purged and wiped", "photo": True},
        {"text": "Grinder burrs brushed"},
        {"text": "Boiler pressure", "reading": "bar", "min": 0.8, "max": 1.5},
    ]},
    "washroom_rounds": {"name": "Washroom rounds", "kind": "during", "recurrence": "daily", "due": time(18, 0),
                        "about": "Clean, stocked, dry. Customers notice this first.", "items": [
        {"text": "Floor dry and clean"}, {"text": "Soap and tissue refilled"},
        {"text": "Bin emptied"}, {"text": "Smells fresh", "photo": True},
    ]},
    "fire_safety": {"name": "Fire safety (monthly)", "kind": "periodic", "recurrence": "monthly", "due": time(15, 0),
                    "about": "Extinguishers, exits and gas lines.", "items": [
        {"text": "Extinguisher pressure in the green", "photo": True, "critical": True},
        {"text": "Fire exits clear and unlocked", "critical": True},
        {"text": "Gas pipes and regulator checked for leaks (soap test)", "critical": True},
        {"text": "First-aid kit stocked"},
    ]},
    "salon_hygiene": {"for": ["salon"], "name": "Salon hygiene (daily)", "kind": "periodic", "recurrence": "daily", "due": time(12, 0),
                      "about": "Tools, towels and stations, the way clients expect.", "items": [
        {"text": "Steriliser running at the right temperature", "reading": "°C", "min": 121, "critical": True},
        {"text": "Fresh towels for every client"},
        {"text": "Single-use files and buffers thrown away"},
        {"text": "Stations wiped with disinfectant between clients", "photo": True},
    ]},
    "bakery_temps": {"for": ["bakery"], "name": "Oven & display case log", "kind": "during", "recurrence": "daily",
                     "due": time(16, 0), "about": "Oven heat and the cream-cake chiller, morning to night.", "items": [
        {"text": "Oven at baking heat", "reading": "Oven °C", "min": 160, "max": 230},
        {"text": "Display chiller, morning", "reading": "°C", "min": 1, "max": 5, "critical": True},
        {"text": "Display chiller, afternoon", "reading": "°C", "min": 1, "max": 5, "critical": True},
        {"text": "Display chiller, night", "reading": "°C", "min": 1, "max": 5, "critical": True},
        {"text": "Cream and butter fridge", "reading": "°C", "min": 1, "max": 4, "critical": True},
    ]},
    "cake_orders": {"for": ["bakery"], "name": "Cake & festival orders", "kind": "periodic", "recurrence": "daily",
                    "due": time(17, 0), "about": "Tomorrow's cakes and sweet boxes, right and on time.", "items": [
        {"text": "Tomorrow's orders given to the baker"},
        {"text": "Name and message on each cake checked", "critical": True},
        {"text": "Advance and balance noted on each order"},
        {"text": "Boxes, candles and knives ready"},
        {"text": "Ready orders labelled with the customer's name", "photo": True},
    ]},
    "expiry_check": {"for": ["retail"], "name": "Expiry date check (weekly)", "kind": "periodic",
                     "recurrence": "weekly", "due": time(16, 0), "weekdays": [2],
                     "about": "No expired pack reaches a customer; near-expiry stock sells first.", "items": [
        {"text": "Dates on milk, curd, bread and eggs", "critical": True},
        {"text": "Dates on biscuits, snacks and packed food"},
        {"text": "Items near expiry moved to the front"},
        {"text": "Expired packs set aside for supplier return", "reading": "Packs"},
    ]},
    "stock_count": {"for": ["retail"], "name": "Stock count (weekly)", "kind": "periodic", "recurrence": "weekly",
                    "due": time(15, 0), "weekdays": [6], "about": "Count what sells most, so orders and profit are right.",
                    "items": [
        {"text": "Count rice, atta, dal, sugar and oil"},
        {"text": "Count the fast-moving packs"},
        {"text": "Enter the counts in Stock", "help": "Stock → Count. Vidhura shows what went missing."},
        {"text": "Make the supplier order list"},
    ]},
    "trial_room_tidy": {"for": ["boutique"], "name": "Trial room rounds", "kind": "during", "recurrence": "daily",
                        "due": time(17, 0), "about": "Clean, tidy trial rooms sell more.", "items": [
        {"text": "Clothes back on hangers"},
        {"text": "Hangers, pins and tags picked up"},
        {"text": "Mirror clean and seat wiped"},
        {"text": "Hook and lock work", "photo": True},
        {"text": "Floor swept"},
    ]},
    "alterations_due": {"for": ["boutique"], "name": "Alterations due today", "kind": "periodic",
                        "recurrence": "daily", "due": time(11, 0), "about": "Every altered piece ready when promised.",
                        "items": [
        {"text": "List the pieces due today", "reading": "Pieces"},
        {"text": "Ready pieces ironed, tagged with the bill number and bagged"},
        {"text": "Customers told their piece is ready"},
        {"text": "Late pieces: new date given to the customer", "critical": True},
    ]},
    "equipment_wipe": {"for": ["gym"], "name": "Equipment wipe-down", "kind": "during", "recurrence": "daily",
                       "due": time(13, 0), "about": "Clean handles and benches, the first thing members notice.",
                       "items": [
        {"text": "Cardio machines: handles, screens and seats"},
        {"text": "Benches and mats"},
        {"text": "Dumbbell handles and bars"},
        {"text": "Spray bottles and towels refilled", "photo": True},
    ]},
    "locker_hygiene": {"for": ["gym"], "name": "Locker & shower hygiene", "kind": "periodic", "recurrence": "daily",
                       "due": time(19, 0), "about": "Showers, lockers and floors: clean, dry and safe.", "items": [
        {"text": "Showers scrubbed and drains clear"},
        {"text": "Floors dry, anti-slip mats in place", "critical": True},
        {"text": "Lockers wiped; lost-and-found cleared"},
        {"text": "Soap and tissue refilled"},
        {"text": "Exhaust fans working"},
    ]},
}


def _add_items(checklist, items) -> None:
    from .models import ChecklistItem

    for i, item in enumerate(items):
        if isinstance(item, str):
            item = {"text": item}
        elif isinstance(item, tuple):
            item = {"text": item[0], "reading": item[1]}
        ChecklistItem.objects.create(checklist=checklist, position=i, text=item["text"],
                                     reading_label=item.get("reading", ""), help_text=item.get("help", ""),
                                     reading_min=item.get("min"), reading_max=item.get("max"),
                                     photo_required=item.get("photo", False), critical=item.get("critical", False))


def install_template(key: str):
    """Add a ready-made checklist from the library (once)."""
    from rest_framework.exceptions import ValidationError

    from .models import Checklist

    t = LIBRARY.get(key)
    if t is None:
        raise ValidationError({"key": "Pick a checklist from the library."})
    if Checklist.objects.filter(name=t["name"]).exists():
        raise ValidationError({"key": "That checklist is already added."})
    checklist = Checklist.objects.create(name=t["name"], kind=t["kind"], recurrence=t["recurrence"], due_time=t["due"],
                                         weekdays=t.get("weekdays", []), position=50)
    _add_items(checklist, t["items"])
    return checklist


def install(template_key: str, first_location, roles: dict) -> None:
    """Create the template's checklists, cleanup lists and starter resources inside the active tenant."""
    from resources.models import Resource

    from .models import Checklist

    def add(name, kind, recurrence, due, weekdays, items, *, resource_kind="", role=None, position=0):
        checklist = Checklist.objects.create(name=name, kind=kind, recurrence=recurrence, due_time=due,
                                             weekdays=weekdays, resource_kind=resource_kind, assignee_role=role,
                                             position=position)
        _add_items(checklist, items)

    for i, (name, kind, recurrence, due, weekdays, items) in enumerate(CHECKLISTS.get(template_key, [])):
        add(name, kind, recurrence, due, weekdays, items, position=i)
    for key in FROM_LIBRARY.get(template_key, ()):
        install_template(key)

    kinds = sorted({kind for kind, *_ in RESOURCES.get(template_key, [])})
    for kind in kinds:
        name, items = CLEANUP_FOR.get(template_key, {}).get(kind) or CLEANUP[kind]
        add(name, "cleanup", "on_demand", None, [], items, resource_kind=kind, role=roles.get("helper"), position=90)

    from resources.models import Floor

    # Tables sit on a floor (cafés, bakeries with seating); chairs, rooms and machines don't need one.
    floor = Floor.objects.create(location=first_location, name="Ground floor") if "table" in kinds else None
    position = 0
    for kind, prefix, count, minutes, capacity in RESOURCES.get(template_key, []):
        for n in range(1, count + 1):
            position += 1
            Resource.objects.create(location=first_location, name=f"{prefix} {n}" if count > 1 else prefix, kind=kind,
                                    cleanup_minutes=minutes, capacity=capacity, position=position,
                                    floor=floor if kind == "table" else None)
