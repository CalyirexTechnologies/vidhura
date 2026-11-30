"""Every permission in the product (spec §6.1). Codes are `module.resource.action`.

The first segment is the module key (tenancy/modules.py). A permission only takes effect when its
module is switched on for the business. Codes ending in `_own` are the "own records only" variant.
Sensitive permissions (cost, profit, pay, full phone numbers, exports) are flagged for the UI.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Perm:
    code: str
    label: str
    sensitive: bool = False

    @property
    def module(self) -> str:
        return self.code.split(".", 1)[0]


_PERMS = [
    # M1 Business & locations
    Perm("business.settings.view", "See business settings"),
    Perm("business.settings.manage", "Change business settings"),
    Perm("business.locations.view", "See locations"),
    Perm("business.locations.manage", "Add and edit locations"),
    Perm("business.modules.manage", "Switch modules on or off"),
    Perm("business.devices.manage", "Register counter devices"),
    Perm("business.credits.view", "See credits and usage"),
    Perm("business.subscription.manage", "Manage the subscription", sensitive=True),
    Perm("business.ownership.transfer", "Transfer ownership", sensitive=True),
    # M2 People
    Perm("people.members.view", "See the team"),
    Perm("people.members.manage", "Add and edit team members"),
    Perm("people.roles.manage", "Create custom roles"),
    Perm("people.shifts.view", "See shifts"),
    Perm("people.shifts.manage", "Plan shifts"),
    Perm("people.pay.view", "See staff pay and commissions", sensitive=True),
    Perm("people.pay.view_own", "See own pay and commissions"),
    Perm("people.attendance.clock", "Clock in and out"),
    Perm("people.attendance.view", "See everyone's attendance"),
    Perm("people.leave.request", "Ask for leave"),
    Perm("people.leave.approve", "Approve leave"),
    # M12 Audit
    Perm("audit.log.view", "See the audit log"),
    # M27 Tasks & checklists
    Perm("tasks.items.view", "See every task at my locations"),
    Perm("tasks.items.view_own", "See my own tasks"),
    Perm("tasks.items.complete", "Tick off tasks"),
    Perm("tasks.items.manage", "Add and assign tasks"),
    Perm("tasks.checklists.manage", "Edit checklists"),
    Perm("tasks.logs.view", "See checklist and hygiene logs"),
    # M26 Resources & turnover
    Perm("resources.status.view", "See tables, chairs and rooms"),
    Perm("resources.turnover.mark", "Mark in use, needs cleaning and cleaned"),
    Perm("resources.turnover.override", "Skip cleaning (manager override)", sensitive=True),
    Perm("resources.setup.manage", "Add and edit tables, chairs and rooms"),
    # M3 Customers
    Perm("customers.records.view", "See customers"),
    Perm("customers.records.manage", "Add and edit customers"),
    Perm("customers.contact.view", "See full customer phone numbers", sensitive=True),
    Perm("customers.data.export", "Export customers", sensitive=True),
    Perm("customers.credit.override", "Allow udhaar beyond a customer's limit"),
    Perm("customers.khata.writeoff", "Write off udhaar that won't be paid", sensitive=True),
    # M4 Catalogue
    Perm("catalog.items.view", "See the catalogue"),
    Perm("catalog.items.manage", "Edit the catalogue"),
    Perm("catalog.prices.manage", "Change prices"),
    Perm("catalog.cost.view", "See item and service costs", sensitive=True),
    # M5 Sales
    Perm("sales.checkout.use", "Bill customers"),
    Perm("sales.orders.view", "See all orders"),
    Perm("sales.orders.view_own", "See own orders"),
    Perm("sales.discount.give", "Give discounts up to the cap"),
    Perm("sales.discount.above_cap", "Give discounts above the cap"),
    Perm("sales.refund.request", "Request refunds"),
    Perm("sales.refund.approve", "Approve refunds and voids"),
    Perm("sales.drawer.manage", "Open and close the cash drawer"),
    Perm("sales.quotes.manage", "Create quotes and invoices"),
    # M6 Payments
    Perm("payments.entries.record", "Record payments"),
    Perm("payments.entries.view", "See payments"),
    # M7 Expenses & profit
    Perm("money.expenses.view", "See expenses"),
    Perm("money.expenses.manage", "Record expenses"),
    Perm("money.expenses.approve", "Approve expenses and pay back claims"),
    Perm("money.claims.submit", "Claim money spent for the business"),
    Perm("money.profit.view", "See profit and margins", sensitive=True),
    # M8 Reports
    Perm("reports.sales.view", "See sales reports"),
    Perm("reports.data.export", "Export reports", sensitive=True),
    # M9 AI Manager
    Perm("ai.chat.use", "Chat with the AI Manager"),
    Perm("ai.proposals.view", "See AI proposals"),
    Perm("ai.proposals.approve", "Approve AI proposals"),
    Perm("ai.autopilot.manage", "Set autopilot rules"),
    # M13 Appointments
    Perm("appointments.calendar.view", "See all calendars"),
    Perm("appointments.calendar.view_own", "See own calendar"),
    Perm("appointments.bookings.manage", "Book, move and cancel appointments"),
    # M14 Tables & kitchen
    Perm("tables.floor.use", "Use the floor plan"),
    Perm("tables.floor.manage", "Edit the floor plan"),
    Perm("tables.kitchen.use", "Use the kitchen display"),
    # M15 Inventory
    Perm("inventory.stock.view", "See stock"),
    Perm("inventory.stock.manage", "Manage stock and purchases"),
    Perm("inventory.po.approve", "Reverse purchases and approve large orders"),
    Perm("inventory.wastage.record", "Record wastage"),
    Perm("inventory.count.do", "Count stock"),
    # M16 Memberships, packages & gift cards
    Perm("memberships.plans.view", "See memberships and packages"),
    Perm("memberships.plans.manage", "Manage memberships and packages"),
    # M17 Marketing Studio
    Perm("marketing.campaigns.manage", "Create campaigns"),
    Perm("marketing.campaigns.send", "Send campaigns"),
    Perm("marketing.social.publish", "Publish social posts"),
    Perm("marketing.ads.spend", "Spend ad budget", sensitive=True),
    Perm("marketing.coupons.manage", "Manage coupons and offers"),
    # M18 Influencers
    Perm("influencers.collabs.manage", "Manage influencer collaborations"),
    # M19 Floor intelligence
    Perm("floor.cameras.view", "See camera alerts"),
    Perm("floor.cameras.manage", "Set up cameras"),
    Perm("floor.cameras.team", "See the team's camera alerts (cleaning, hygiene)"),
    # M20 Online store
    Perm("store.page.manage", "Edit the online page and store"),
    Perm("store.orders.manage", "Handle online orders"),
    # M21 Leads
    Perm("leads.pipeline.view", "See all leads"),
    Perm("leads.pipeline.view_own", "See own leads"),
    Perm("leads.pipeline.manage", "Manage leads"),
    # M22 Loyalty, referrals & reviews
    Perm("loyalty.programs.manage", "Manage loyalty and referrals"),
    Perm("loyalty.rewards.redeem", "Redeem rewards at checkout"),
    # M23 Growth analytics
    Perm("growth.dashboard.view", "See the growth funnel"),
    # M24 Jobs & field service
    Perm("jobs.jobs.view", "See jobs"),
    Perm("jobs.jobs.manage", "Schedule and dispatch jobs"),
    # M25 Receipt ads
    Perm("receipt_ads.receipts.design", "Design receipts"),
    Perm("receipt_ads.advertisers.accept", "Accept advertisers on receipts"),
]

CATALOG: dict[str, Perm] = {p.code: p for p in _PERMS}
