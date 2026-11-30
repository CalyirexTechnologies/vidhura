"""System role templates (spec §6.2). Installed per business from its industry template.

`grants` are patterns: `*` matches anything, `!code` removes. Patterns are expanded at check time,
so the Owner automatically gets permissions added in later releases.
`rank`: lower is more powerful. Nobody can give a role ranked above their own (spec §6.3).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class RoleTemplate:
    key: str
    name: str
    rank: int
    scope: str  # "all" locations or "assigned" locations by default
    grants: tuple[str, ...]
    description: str = ""
    assignable: bool = True


FRONT_LINE = ("tasks.items.view_own", "tasks.items.complete", "resources.status.view", "resources.turnover.mark",
              "people.attendance.clock", "people.leave.request", "people.shifts.view", "money.claims.submit",
              "inventory.wastage.record", "inventory.count.do", "floor.cameras.team",
              "ai.chat.use")  # everyone can talk to Vidhura; answers follow their own permissions

SYSTEM_ROLES: dict[str, RoleTemplate] = {
    r.key: r
    for r in [
        RoleTemplate("owner", "Owner", 0, "all", ("*",), "Owns the business. Everything, including subscription."),
        RoleTemplate(
            "admin", "Admin", 10, "all",
            ("*", "!business.subscription.manage", "!business.ownership.transfer"),
            "Runs the business for the owner.",
        ),
        RoleTemplate(
            "location_manager", "Manager", 20, "assigned",
            (
                "business.settings.view", "business.locations.view", "business.devices.manage", "business.credits.view",
                "people.members.view", "people.members.manage", "people.shifts.*", "people.pay.view", "people.attendance.*",
                "people.leave.*",
                "audit.log.view",
                "customers.records.*", "customers.contact.view", "customers.credit.override",
                "catalog.items.view", "catalog.prices.manage", "catalog.cost.view",
                "sales.*", "payments.*", "money.*", "reports.sales.view",
                "ai.chat.use", "ai.proposals.view", "ai.proposals.approve",
                "appointments.*", "tables.*", "inventory.*", "memberships.*",
                "marketing.campaigns.*", "marketing.social.publish", "marketing.coupons.manage",
                "leads.*", "loyalty.*", "growth.dashboard.view", "floor.cameras.view", "floor.cameras.team",
                "store.orders.manage", "jobs.*", "receipt_ads.receipts.design", "tasks.*", "resources.*",
            ),
            "Runs one or more outlets.",
        ),
        RoleTemplate(
            "team_member", "Team member", 45, "assigned",
            (
                "sales.checkout.use", "sales.orders.view_own", "sales.discount.give", "sales.refund.request",
                "sales.drawer.manage", "payments.entries.record", "customers.records.view", "customers.records.manage",
                "catalog.items.view", "appointments.calendar.view_own", "tables.floor.use", "tables.kitchen.use",
                "loyalty.rewards.redeem", *FRONT_LINE,
            ),
            "Everyday work: billing, customers, the floor, to-do, attendance. Big discounts and refunds need a manager.",
        ),
        RoleTemplate(
            "accountant", "Accountant", 30, "all",
            (
                "business.settings.view", "business.locations.view", "business.credits.view",
                "sales.orders.view", "payments.entries.view", "money.*", "reports.*",
                "audit.log.view", "people.pay.view", "catalog.items.view", "catalog.cost.view",
                "inventory.stock.view", "tasks.logs.view",
            ),
            "Books and tax. Read-only.",
        ),
        RoleTemplate(
            "front_desk", "Front Desk", 40, "assigned",
            (
                "appointments.calendar.view", "appointments.bookings.manage",
                "customers.records.view", "customers.records.manage", "customers.contact.view",
                "sales.checkout.use", "sales.orders.view", "sales.discount.give", "payments.entries.record",
                "memberships.plans.view", "loyalty.rewards.redeem", "catalog.items.view", "ai.chat.use",
                "leads.pipeline.view_own", *FRONT_LINE,
            ),
            "Reception: bookings, check-in, payments.",
        ),
        RoleTemplate(
            "cashier", "Cashier", 50, "assigned",
            (
                "sales.checkout.use", "sales.orders.view_own", "sales.discount.give", "sales.refund.request",
                "sales.drawer.manage", "payments.entries.record", "customers.records.view",
                "catalog.items.view", "loyalty.rewards.redeem", "tables.floor.use", *FRONT_LINE,
            ),
            "Counter billing. Refunds and big discounts need approval.",
        ),
        RoleTemplate(
            "service_staff", "Service Staff", 50, "assigned",
            (
                "appointments.calendar.view_own", "customers.records.view", "people.pay.view_own",
                "sales.orders.view_own", "catalog.items.view", "ai.chat.use", *FRONT_LINE,
            ),
            "Delivers services. Sees own calendar and commissions; customer phones masked.",
        ),
        RoleTemplate(
            "server", "Server", 60, "assigned",
            ("tables.floor.use", "sales.checkout.use", "sales.orders.view_own", "catalog.items.view", *FRONT_LINE),
            "Tables and orders.",
        ),
        RoleTemplate("kitchen", "Kitchen", 70, "assigned", ("tables.kitchen.use", "tasks.items.view_own",
                                                           "tasks.items.complete", "people.attendance.clock",
                                                           "people.leave.request", "people.shifts.view",
                                                           "inventory.wastage.record", "inventory.count.do", "floor.cameras.team"),
                     "Kitchen display, wastage and own to-do list."),
        RoleTemplate(
            "helper", "Helper / Housekeeping", 70, "assigned", FRONT_LINE,
            "Cleaning, prep and errands: own to-do list and the cleaning cycle. Can be PIN-only.",
        ),
        RoleTemplate(
            "inventory_keeper", "Inventory Keeper", 50, "assigned",
            ("inventory.stock.view", "inventory.stock.manage", "inventory.wastage.record", "inventory.count.do",
             "catalog.items.view", "tasks.items.view_own",
             "tasks.items.complete", "people.attendance.clock", "people.leave.request", "people.shifts.view"),
            "Stock, counts, suppliers.",
        ),
        RoleTemplate(
            "marketer", "Marketer", 40, "all",
            (
                "marketing.*", "!marketing.ads.spend", "loyalty.programs.manage", "growth.dashboard.view",
                "influencers.*", "leads.pipeline.view", "customers.records.view",
                "receipt_ads.receipts.design", "ai.chat.use", "ai.proposals.view", "business.credits.view",
            ),
            "Growth. No phone export; ad spend needs approval.",
        ),
        RoleTemplate(
            "sales_executive", "Sales Executive", 50, "assigned",
            (
                "leads.pipeline.view_own", "leads.pipeline.manage", "sales.quotes.manage",
                "customers.records.view", "customers.records.manage", "catalog.items.view", "ai.chat.use",
            ),
            "Leads, quotes and follow-ups.",
        ),
        RoleTemplate(
            "viewer", "Viewer", 80, "all",
            ("reports.sales.view", "growth.dashboard.view", "business.settings.view", "business.locations.view"),
            "Read-only dashboards. No personal data.",
        ),
        RoleTemplate(
            "ai_manager", "AI Manager", 90, "all",
            ("*.view", "*.view_own", "!customers.contact.view", "!people.pay.view"),
            "The AI. Reads what it is allowed to and only proposes changes (spec §6.5).",
            assignable=False,
        ),
    ]
}
