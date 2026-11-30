"""The module registry (spec §3, §7). Core modules are always on; the rest are switched per business.

`available` says whether the module's screens are built yet. Nav items of unbuilt modules still show
(as "coming soon") so owners can see the whole product taking shape.
Labels may use template wording like {catalog}; the web app also has per-language labels by key.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class NavItem:
    key: str
    label: str
    href: str
    group: str
    perms: tuple[str, ...] = ()  # any one of these; empty = any member
    available: bool = False
    front_line: bool = False  # shown in a counter PIN session (spec §5)


@dataclass(frozen=True)
class Module:
    key: str
    label: str
    spec: str
    core: bool
    available: bool
    description: str
    nav: tuple[NavItem, ...] = ()


NAV_GROUPS = [("home", "Home"), ("run", "Run"), ("grow", "Grow"), ("money", "Money"), ("settings", "Settings")]

_MODULES = [
    Module("business", "Business & locations", "M1", True, True, "Profile, locations, GSTIN, devices, modules.", (
        NavItem("settings.business", "Business", "/app/settings/business", "settings", ("business.settings.view",), True),
        NavItem("settings.locations", "Locations", "/app/settings/locations", "settings", ("business.locations.view",), True),
        NavItem("settings.modules", "Modules", "/app/settings/modules", "settings", ("business.settings.view",), True),
        NavItem("settings.devices", "Devices", "/app/settings/devices", "settings", ("business.devices.manage",), True),
        NavItem("settings.whatsapp", "WhatsApp", "/app/settings/whatsapp", "settings", ("business.settings.manage",),
                True),
        NavItem("settings.credits", "Credits & usage", "/app/settings/credits", "settings", ("business.credits.view",), True),
        NavItem("settings.reports", "Daily report", "/app/settings/reports", "settings", ("reports.sales.view",), True),
    )),
    Module("people", "Staff & roles", "M2", True, True, "Team, roles, shifts, commissions.", (
        NavItem("attendance", "Attendance", "/app/attendance", "home",
                ("people.attendance.clock", "people.attendance.view"), True, True),
        NavItem("settings.team", "Team", "/app/settings/team", "settings", ("people.members.view",), True),
        NavItem("settings.roles", "Roles", "/app/settings/roles", "settings", ("people.members.view",), True),
    )),
    Module("audit", "Audit log", "M12", True, True, "Every change, who made it and when.", (
        NavItem("settings.audit", "Audit log", "/app/settings/audit", "settings", ("audit.log.view",), True),
    )),
    Module("tasks", "To-do & checklists", "M27", True, True, "Opening, closing, rounds, cleanup; logs for inspections.", (
        NavItem("todo", "To-do", "/app/todo", "home", ("tasks.items.view", "tasks.items.view_own"), True, True),
        NavItem("settings.checklists", "Checklists", "/app/settings/checklists", "settings", ("tasks.checklists.manage",),
                True),
        NavItem("settings.licences", "Licences & renewals", "/app/settings/licences", "settings",
                ("business.settings.view", "tasks.items.manage"), True),
    )),
    Module("resources", "{resources}", "M26", True, True, "Cleaning between every customer: ready, in use, cleaning.", (
        NavItem("floor_board", "{resources}", "/app/floor-board", "run", ("resources.status.view",), True, True),
    )),
    Module("customers", "{customers}", "M3", True, True, "Customer list, consent, segments, credit, wallet.", (
        NavItem("customers", "{customers}", "/app/customers", "grow", ("customers.records.view",), True),
    )),
    Module("catalog", "{catalog}", "M4", True, True, "Products, services, packages, prices, tax codes.", (
        NavItem("catalog", "{catalog}", "/app/catalog", "run", ("catalog.items.view",), True),
    )),
    Module("sales", "Sales", "M5", True, True, "POS, order hub, quotes, invoices, receipts.", (
        NavItem("sell", "Sell", "/app/sell", "run", ("sales.checkout.use",), True, True),
        NavItem("orders", "Orders", "/app/orders", "run", ("sales.orders.view", "sales.orders.view_own"), True, True),
        NavItem("settings.billing", "Billing", "/app/settings/billing", "settings", ("business.settings.manage",), True),
    )),
    Module("payments", "Payments", "M6", True, True, "UPI, cards, cash, credit, wallet.", ()),
    Module("money", "Expenses & profit", "M7", True, True, "Expenses, P&L, margins, GST summary.", (
        NavItem("money", "Expenses & profit", "/app/money", "money",
                ("money.expenses.view", "money.profit.view", "money.claims.submit"), True, True),
    )),
    Module("reports", "Reports", "M8", True, True, "Sales, staff, customers, tax.", (
        NavItem("reports", "Reports", "/app/reports", "money", ("reports.sales.view",), True),
    )),
    Module("ai", "AI Manager", "M9", True, True, "Morning brief, proposals, chat and voice.", (
        NavItem("ai", "Ask Vidhura", "/app/ai", "home",
                ("ai.chat.use", "ai.proposals.view", "inventory.wastage.record", "money.claims.submit",
                 "tasks.items.manage"), True),
    )),
    Module("appointments", "{bookings}", "M13", False, False, "Calendars, online booking, reminders.", (
        NavItem("bookings", "{bookings}", "/app/bookings", "run",
                ("appointments.calendar.view", "appointments.calendar.view_own"), front_line=True),
    )),
    Module("tables", "Tables & kitchen", "M14", False, True, "Table orders, KOT, kitchen display.", (
        NavItem("kitchen", "Kitchen", "/app/kitchen", "run", ("tables.kitchen.use",), True, True),
    )),
    Module("inventory", "Inventory & purchasing", "M15", False, True, "Stock, recipes, suppliers, POs.", (
        NavItem("inventory", "Stock", "/app/inventory", "run",
                ("inventory.stock.view", "inventory.wastage.record", "inventory.count.do"), True, True),
    )),
    Module("memberships", "Memberships & packages", "M16", False, False, "Packages, memberships, gift cards.", (
        NavItem("memberships", "Memberships", "/app/memberships", "grow", ("memberships.plans.view",)),
    )),
    Module("marketing", "Marketing Studio", "M17", False, True, "Campaigns, social, offers, journeys.", (
        NavItem("marketing", "Marketing", "/app/marketing", "grow", ("marketing.campaigns.manage",), True),
    )),
    Module("influencers", "Influencers", "M18", False, False, "Collaborations, codes, ROI.", (
        NavItem("influencers", "Influencers", "/app/influencers", "grow", ("influencers.collabs.manage",)),
    )),
    Module("floor", "Floor intelligence", "M19", False, True, "Camera checks for tables and queues.", (
        NavItem("floor", "Cameras", "/app/cameras", "run", ("floor.cameras.view", "floor.cameras.team"), True, True),
    )),
    Module("store", "Online store & channels", "M20", False, False, "Online page, ordering, WhatsApp orders.", (
        NavItem("store", "Online store", "/app/store", "grow", ("store.page.manage", "store.orders.manage")),
    )),
    Module("leads", "Leads & pipeline", "M21", False, False, "Enquiries, follow-ups, quotes.", (
        NavItem("leads", "Leads", "/app/leads", "grow", ("leads.pipeline.view", "leads.pipeline.view_own")),
    )),
    Module("loyalty", "Loyalty, referrals & reviews", "M22", False, True, "Points, stamps, referrals, reviews.", (
        NavItem("loyalty", "Loyalty & reviews", "/app/loyalty", "grow", ("loyalty.programs.manage",), True),
    )),
    Module("growth", "Growth analytics", "M23", False, False, "One funnel across online, campaigns and store.", (
        NavItem("growth", "Growth", "/app/growth", "grow", ("growth.dashboard.view",)),
    )),
    Module("jobs", "Jobs & field service", "M24", False, False, "On-site jobs, technicians, AMCs.", (
        NavItem("jobs", "Jobs", "/app/jobs", "run", ("jobs.jobs.view",)),
    )),
    Module("receipt_ads", "Ads", "M25", False, True, "Your promotions and partner brands on the customer screen "
           "and on bills, and what partner ads earn.", (
        NavItem("ads", "Ads", "/app/ads", "grow", ("receipt_ads.receipts.design", "receipt_ads.advertisers.accept"),
                True),
        NavItem("display", "Customer screen", "/app/display", "run", ("sales.checkout.use",), True, True),
    )),
]

MODULES: dict[str, Module] = {m.key: m for m in _MODULES}
CORE_MODULE_KEYS = frozenset(k for k, m in MODULES.items() if m.core)
# What an owner can pick at sign-up: switchable modules whose screens are built.
PICKABLE_MODULE_KEYS = frozenset(k for k, m in MODULES.items() if not m.core and m.available)
HOME_NAV = NavItem("home", "Home", "/app", "home", (), True, True)
