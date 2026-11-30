"""Every operation in the app, by voice (Focus mode) or chat.

The app's own API is the menu. A registry built once from the OpenAPI schema (drf-spectacular) lists each operation
with its inputs, its module, the permission it needs and what it does. Vidhura finds the right one (find_operations),
looks names up to get ids (read: GET only, trimmed hard) and prepares the change (prepare_operation). Nothing changes
until the person says yes. Then the same API call the screens make runs as the person who confirmed, so the view's
own permission check, validation and audit apply exactly as if they had tapped it in.

Left out on purpose: signing in and sessions, guest pages, files (they can't be spoken), device and PIN credentials,
flows that need a QR on the screen, Vidhura's own endpoints (the dedicated tools cover them), anything outside a
business, and anything that changes who owns the business.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.parse
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

METHODS = ("get", "post", "put", "patch", "delete")
DENY = "__deny__"
SAMPLE_ID = "00000000-0000-4000-8000-000000000000"
MAX_FOUND = 6
MAX_ROWS = 8


class OperationFailed(APIException):
    """The app refused the change (validation, permission). `detail` is plain words to say."""

    status_code = 400
    default_code = "operation_failed"


# ---- who is acting -------------------------------------------------------------------------------------------------
# A voice session can be a counter PIN session, which may only reach front-line screens. The view running the tool
# binds its own sign-in here, so the in-app call carries the same session (and its limits), not a fuller one.

_session: ContextVar[tuple | None] = ContextVar("operations_session", default=None)


@contextmanager
def acting_as(request):
    token = _session.set((getattr(request.user, "id", None), getattr(request, "auth", None),
                          getattr(request, "session_scope", "user")))
    try:
        yield
    finally:
        _session.reset(token)


def _scope() -> str:
    bound = _session.get()
    return bound[2] if bound else "user"


# ---- the registry --------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Field:
    name: str
    type: str = "string"  # string | integer | number | boolean | uuid | date | datetime | decimal | array | object
    required: bool = False
    enum: tuple = ()
    nullable: bool = False
    help: str = ""
    items: tuple = ()  # sub-fields of an object, or of each object in an array
    item_type: str = ""
    default: str = ""  # the app's own default, as JSON ("" when it has none)


@dataclass(frozen=True)
class Op:
    id: str
    method: str
    path: str
    params: tuple
    module: str
    title: str
    about: str
    fields: tuple
    query: tuple
    perm: object
    pin: bool
    sends: str  # "" | whatsapp | sms | email | message
    money: bool
    kind: str  # create | update | destroy | read | action
    action: str  # the custom action's words (approve, void, collect...)
    words: dict  # term -> weight, for search
    replaces: bool = False  # PUT: send every field
    read_only: tuple = ()  # inputs the app sets itself (they can't be sent)

    @property
    def writes(self) -> bool:
        return self.method != "GET"


# Paths left out, and why (checked in order; the first that matches wins).
EXCLUDE = [
    (r"^/api/auth/", "signing in"),
    (r"^/api/(session|me)/", "the person's own session"),
    (r"^/api/public/", "guest pages (no sign-in)"),
    (r"^/api/ai/", "Vidhura itself (its own tools cover these)"),
    (r"^/api/devices/", "device tokens"),
    (r"^/api/members/\{[^}]+\}/pin/", "PINs are credentials"),
    (r"^/api/businesses/", "making a new business"),
    (r"^/api/integrations/google/places/", "sign-up search on Google"),
    (r"^/api/payments/upi/", "needs the QR on the screen"),
    (r"^/api/whatsapp/(logout/)?$", "linking WhatsApp needs the QR on the screen", ("post",)),
    (r"^/api/display/", "the customer-facing screen's feed"),
]
EXCLUDE_IDS = {
    "money_expenses_export_retrieve": "a file download",
    "audit_export_retrieve": "a file download",
    "money_ca_pack_retrieve": "a file download",
}

# Operations that send a message to someone, and how.
SENDS = {
    "orders_send_bill_create": "whatsapp", "orders_email_bill_create": "email",
    "orders_create": "whatsapp",  # a paid bill goes to the customer's WhatsApp/email when they gave one
    "orders_pay_create": "whatsapp",  # paying a held bill sends it the same way checkout does
    "marketing_campaigns_send_create": "message", "members_create": "sms", "home_digest_create": "whatsapp",
    "whatsapp_test_create": "whatsapp",
    "customers_send_message_create": "message",  # WhatsApp or email to one customer (its channel says which)
    "messages_send_bill_create": "message",  # a paid bill to its customer, WhatsApp or email, tracked
    "home_eod_report_email_create": "email",  # the end-of-day sales report to the owner's report address
}
# Operations that move money.
MONEY = {
    "orders_create", "orders_pay_create", "orders_refund_create", "refunds_approve_create", "customers_collect_create",
    "customers_write_off_create", "inventory_suppliers_pay_create", "money_expenses_pay_back_create",
    "money_recurring_pay_create", "people_payroll_create", "credits_buy_create", "drawer_close_create",
    "drawer_open_create",
}

MODULES = {
    "orders": "sales", "sales": "sales", "refunds": "sales", "kitchen": "sales", "drawer": "sales",
    "catalog": "menu", "inventory": "stock", "money": "money", "customers": "customers", "loyalty": "customers",
    "feedback": "customers", "people": "staff", "members": "staff", "resources": "tables", "floors": "tables",
    "tasks": "tasks", "checklists": "tasks", "marketing": "marketing", "ads": "marketing", "home": "home",
    "reports": "reports", "audit": "audit", "cctv": "cameras", "vision": "cameras", "credits": "credits",
    "message-templates": "customers", "messages": "customers",
}

# operation id | what it does | more words people use for it
CURATED_TEXT = """
ads_items_create | Add an ad or promotion for the customer screen and bills | advert banner promotion
ads_items_partial_update | Change an ad or promotion | advert banner
ads_items_destroy | Remove an ad or promotion | advert banner delete
ads_items_decide_create | Accept or decline a partner brand's ad | approve reject advert
audit_list | Activity log: who changed what and when | history changes log
audit_summary_retrieve | Risky actions by person in the last days | fraud suspicious
catalog_addon_groups_list | List add-on groups (extras, milk options) | addon extra topping option modifier
catalog_addon_groups_create | Add an add-on group (extra cheese, oat milk) | addon extra topping option modifier
catalog_addon_groups_partial_update | Change an add-on group | addon extra topping option modifier
catalog_categories_list | List menu categories | menu section
catalog_categories_create | Add a menu category | menu section
catalog_categories_partial_update | Change or rename a menu category | menu section rename
catalog_import_create | Import a whole menu or price list at once | menu upload many items
catalog_item_extras_combo_update | Set up a combo meal | combo deal meal
catalog_item_extras_history_list | Price history of a menu item | price changes old price
catalog_item_extras_location_prices_update | Set a menu item's price at one outlet | outlet branch price rate
catalog_item_extras_bulk_create | Change many menu items at once (prices by percent, category, hide) | bulk all increase decrease percent
catalog_items_list | Find menu items by name (dishes, drinks, products, services) | menu dish item product price rate
catalog_items_create | Add a menu item | menu dish item product service new price
catalog_items_retrieve | Look up one menu item | menu dish item
catalog_items_partial_update | Change a menu item: price, name, category, GST, hide or show | menu dish item price rate cost rename increase decrease
catalog_items_sold_out_create | Mark a menu item sold out today, or back on sale | sold out finished khatam available
cctv_cameras_list | List cameras | camera cctv
cctv_cameras_create | Add a camera | camera cctv
cctv_cameras_partial_update | Change a camera | camera cctv
cctv_cameras_video_destroy | Remove a camera's test video | test video demo footage cctv
cctv_cameras_setup_retrieve | Camera dress-code presets and what camera checks cost per hour | camera cost credits preset
cctv_alerts_list | Camera alerts: hygiene and dress-code rule breaks today (gloves, uniform, cap, hairnet, mask, jewellery) | camera alert hygiene gloves uniform apron cap hairnet mask dress code cctv violation
cctv_alerts_acknowledge_create | Acknowledge a camera alert | camera alert seen dealt ok hygiene
cctv_alerts_false_alarm_create | Mark a camera alert as a false alarm | camera alert wrong mistake false alarm
vision_timings_retrieve | Service timings today from the CCTV camera: how fast tables are turning, time to order, food and bill | service timings speed fast slow tables turning turnover time to order wait waiting how long food bill average cctv camera
vision_occupancy_list | Which tables the CCTV camera sees occupied now and for how long | how long table occupied busy free sitting seated since minutes cctv camera
vision_visits_list | Table visits seen by the CCTV camera today: sat, party size, first approach, left, service timings | table visit guests party sat left occupied how long approach waiter time to order cctv camera
vision_cameras_list | List CCTV (Frigate) cameras that watch tables | cctv frigate camera table zone live
vision_cameras_zones_update | Set which table a CCTV camera zone watches | cctv frigate camera zone map table
checklists_list | List checklists | checklist opening closing cleaning
checklists_create | Make a checklist | checklist opening closing cleaning
checklists_partial_update | Change a checklist | checklist
checklists_templates_create | Add a ready-made checklist (food safety, temperatures, machine care) | checklist template
credits_retrieve | Vidhura credits left and usage | credits balance
credits_buy_create | Buy a pack of Vidhura credits (pay by UPI) | credits recharge top up
customers_list | Find customers by name or phone | customer client guest regular khata udhaar
customers_create | Add a customer | customer client guest regular new phone
customers_retrieve | One customer's details, visits and udhaar balance | customer khata udhaar balance contact number phone email show
customers_partial_update | Change a customer's details (name, phone, email, udhaar limit, birthday, notes, said yes to offers) | customer edit rename email udhaar limit credit marketing consent opt agreed offers
customers_collect_create | Collect udhaar: record money a customer paid back | udhaar udhar khata credit dues received collect paid settle
customers_write_off_create | Write off a customer's udhaar | udhaar khata forgive bad debt waive
customers_lookup_create | Find a customer by phone number | customer phone search
customers_add_phone_create | Give a customer another phone number | second number alternate mobile whatsapp phone
customers_remove_phone_create | Take a phone number off a customer | number phone remove delete
customers_link_service_create | Link a customer to one of your services or plans | assign service plan membership package subscription
customers_unlink_service_create | Unlink a service or plan from a customer | remove service plan membership
customers_message_preview_retrieve | Preview a WhatsApp or email message to one customer: template filled in, which number, bill attached | message whatsapp email preview reminder payment template invoice bill show before sending
customers_send_message_create | Send a WhatsApp or email message to one customer (after the preview) | message whatsapp email send reminder payment template invoice bill
customers_messages_list | A customer's messages and whether each was delivered or read | message delivered status history whatsapp email read ticks check
message_templates_list | Message templates for WhatsApp and email | template message reminder
message_templates_create | Save a new WhatsApp or email message template | template message new
message_templates_partial_update | Change a message template | template message edit wording
message_templates_destroy | Remove a message template | template delete
messages_list | Messages sent to customers, with delivery status | message delivered status whatsapp email
messages_retrieve | One message sent to a customer and whether it was delivered | message delivered status check
messages_bill_preview_retrieve | Preview a paid bill or receipt going to its customer on WhatsApp or email (which number, PDF attached) | bill receipt invoice preview whatsapp email paid
messages_send_bill_create | Paid bill to its customer with the PDF, and track delivery (WhatsApp or email) | receipt invoice email pdf delivered tracked
drawer_current_retrieve | Cash drawer now: opening float and expected cash | cash galla till
drawer_open_create | Open the cash drawer with a float | cash galla till opening float
drawer_close_create | Close the cash drawer: count the cash | cash galla till closing count day end
feedback_list | Customer feedback after visits | review rating complaint
feedback_partial_update | Mark customer feedback resolved | complaint resolved review
floors_list | List floors and sections | floor section terrace
floors_create | Add a floor or section | floor section terrace
floors_partial_update | Change or rename a floor or section | floor section terrace
floors_destroy | Remove a floor or section | floor section terrace delete
home_digest_retrieve | Today's report as it would be sent | daily report digest summary
home_digest_create | Send me today's report on WhatsApp now | daily report digest summary
home_digest_settings_update | Change the daily report settings: WhatsApp times, the address it is emailed to, its time, time zone and sections | daily report digest time address recipient settings
home_eod_report_retrieve | Today's sales report: total sales, bills, payments by method, dues, sales by item, new customers, refunds, discounts, GST, vs yesterday | how were today sales revenue report end of day eod summary takings collection
home_eod_report_email_create | Email the end-of-day sales report to the owner now | email mail report send owner daily end of day sales
home_eod_report_deliveries_list | Whether the daily report emails went out: sent, held, failed, retrying | report email sent failed delivery status log
home_feed_list | What needs attention now | attention alerts
home_targets_list | Daily sales targets | target goal
home_targets_update | Set the daily sales target | target goal
integrations_google_link_create | Connect an outlet to its Google listing | google maps reviews
integrations_google_reviews_retrieve | Google rating and latest reviews | google reviews rating
inventory_counts_list | Stock counts | stock take count audit physical
inventory_counts_create | Start a stock count | stock take count audit physical
inventory_counts_save_create | Save counted quantities in a stock count | stock take count
inventory_counts_finish_create | Finish a stock count and adjust stock | stock take count
inventory_counts_cancel_create | Cancel a stock count | stock take count
inventory_items_list | Find stock items (ingredients, consumables) | stock ingredient raw material inventory
inventory_items_create | Add a stock item (ingredient or consumable) | stock ingredient raw material inventory new
inventory_items_partial_update | Change a stock item (cost, unit, keep-at-least level, supplier) | stock ingredient par cost reorder
inventory_items_movements_list | A stock item's movements | stock history in out
inventory_items_levels_retrieve | Stock levels: out, low, days left, what to reorder | stock low out finished reorder
inventory_orders_list | Purchase orders to suppliers | po purchase order supplier
inventory_orders_create | Make a purchase order to a supplier | po purchase order supplier stock buy
inventory_orders_cancel_create | Cancel a purchase order | po purchase order
inventory_orders_receive_create | Receive a purchase order (the goods arrived) | po delivery arrived received goods
inventory_orders_sent_create | Mark a purchase order as sent to the supplier | po sent
inventory_orders_from_suggestions_create | Make purchase orders for everything running low | po reorder low stock
inventory_orders_suggestions_retrieve | What to order now, by supplier | reorder low stock
inventory_purchases_list | Purchases from suppliers (goods received, invoices) | purchase bought invoice goods supplier bill
inventory_purchases_create | Record a purchase from a supplier (goods bought, invoice) | purchase bought buy invoice goods received supplier bill maal stock
inventory_purchases_update | Change a draft purchase | purchase invoice
inventory_purchases_post_create | Put a purchase into stock | purchase post stock
inventory_purchases_reverse_create | Reverse a purchase already in stock | purchase undo reverse
inventory_recipes_update | Set a menu item's recipe (stock used per item) | recipe ingredients
inventory_suppliers_list | Find suppliers | supplier vendor wholesaler distributor
inventory_suppliers_create | Add a supplier | supplier vendor wholesaler distributor new
inventory_suppliers_partial_update | Change a supplier's details | supplier vendor
inventory_suppliers_ledger_list | A supplier's account: bills and payments | supplier ledger dues
inventory_suppliers_pay_create | Pay a supplier | supplier vendor payment pay dues settle
inventory_suppliers_balances_retrieve | What we owe each supplier | supplier dues owe
inventory_wastage_list | Wastage recorded (this week, by item and value) | waste wastage spoiled thrown how much
inventory_wastage_create | Record wastage (stock thrown away or spoiled) | waste wastage spoiled expired burnt thrown spilled
licences_list | Licences and permits (FSSAI, trade licence, fire NOC, insurance) and when they expire | licence license permit fssai trade fire noc expiry expiring due renew
licences_create | Add a licence or permit with its number and expiry date | licence license permit fssai trade fire noc new expiry
licences_partial_update | Change a licence (number, expiry date, reminder) | licence license permit edit expiry
licences_renew_create | Renew a licence: its new expiry date | licence license permit renew renewed extend
licences_destroy | Remove a licence | licence license permit delete remove
kitchen_tickets_list | Kitchen queue now: tickets (KOT) still pending, oldest first | kot kitchen ticket order pending preparing queue cooking waiting food
kitchen_tickets_advance_create | Move a kitchen ticket (KOT) on: preparing, ready, served | kot kitchen ready done food served
kitchen_tickets_back_create | Move a kitchen ticket (KOT) back a step | kot kitchen undo
locations_list | List outlets | outlet branch location shop
locations_create | Add an outlet | outlet branch location shop new
locations_partial_update | Change an outlet's details (name, address, GSTIN, hours) | outlet branch location
loyalty_customers_retrieve | A customer's loyalty points | points loyalty reward
loyalty_customers_create | Add or take away a customer's loyalty points | points loyalty reward bonus
loyalty_program_update | Change the loyalty rules | points loyalty reward rules
marketing_campaigns_list | My WhatsApp and email campaigns: status, how many got it, came back, sales | campaign campaigns broadcast promotion show my last latest results how did
marketing_campaigns_create | Draft a WhatsApp or email campaign to customers | campaign broadcast promotion message
marketing_campaigns_send_create | Send a drafted campaign; an email campaign is approved exactly as previewed, then sent within the daily limit | campaign broadcast send blast approve
marketing_campaigns_cancel_create | Cancel a campaign, or stop an email campaign that is still sending | campaign stop
marketing_campaigns_partial_update | Edit a draft campaign's subject or message | campaign edit change subject message wording
marketing_campaigns_preview_retrieve | Preview an email campaign exactly as customers get it, before approving | email campaign campaigns preview check show look approve marketing
marketing_campaigns_recipients_list | Who a campaign went to and what happened to each (accepted, failed, clicked, unsubscribed) | campaign recipients results failed clicked unsubscribed
marketing_email_campaigns_draft_create | Draft an email campaign from one sentence: who gets it, and a subject and body from your real services | email campaign promotion offer diwali festival discount newsletter write draft create mail
marketing_email_dashboard_retrieve | How email campaigns did: sent, failed, clicks, unsubscribes, customers who came back, their sales | email campaign results dashboard performance clicks
marketing_email_settings_update | Change the daily email limit, the gap between emails, or the postal address in offer emails | email limit address footer
marketing_suppressions_create | Stop all offer emails to an address (bounced, complained, asked to stop) | email suppress block stop bounce
marketing_contacts_create | Add an email contact | email contact
marketing_images_create | Make an AI image for a post | image photo poster
marketing_influencers_list | Collaborations with local creators | influencer creator youtuber instagram
marketing_influencers_create | Add a creator collaboration | influencer creator youtuber instagram
marketing_influencers_partial_update | Change a creator collaboration | influencer creator
marketing_offers_list | Offer codes | offer discount coupon code promo
marketing_offers_create | Create an offer code (discount) | offer discount coupon code promo new
marketing_offers_partial_update | Change or end an offer code | offer discount coupon code promo
marketing_posts_create | Add a social media post | post instagram facebook social
marketing_posts_partial_update | Change a social media post | post instagram social
marketing_write_create | AI-written drafts for a campaign or post | write message caption
members_list | Find team members (staff) | staff team employee worker member
members_create | Add a team member (they get an invite) | staff team employee worker member hire new
members_retrieve | One team member | staff employee
members_partial_update | Change a team member's role, title or outlets, or suspend them | staff employee role suspend
modules_list | Modules switched on or off | module feature
modules_partial_update | Turn a module on or off | module feature enable disable
money_budgets_list | Monthly budgets by category (marketing, repairs, packaging, rent, salaries…) | budget limit spend cap allowance marketing budget
money_budgets_update | Set or change a monthly budget for a spending group, e.g. marketing ₹5,000 (main, amount_paise; 0 removes it) | budget limit spend cap allowance marketing budget set change raise lower
money_categories_list | Expense categories | expense category
money_categories_create | Add an expense category | expense category
money_categories_partial_update | Change an expense category | expense category
money_expenses_list | Find expenses | expense kharcha spent paid cost
money_expenses_create | Record an expense | expense kharcha spent paid cost rent electricity bill
money_expenses_retrieve | One expense | expense
money_expenses_decide_create | Approve or reject a staff expense claim | claim approve reject reimburse
money_expenses_pay_back_create | Pay back a staff expense claim | claim reimburse pay back
money_expenses_void_create | Cancel (void) an expense entered by mistake | expense cancel delete wrong void
money_profit_retrieve | Profit and loss for a month | profit loss p&l
money_recurring_list | Regular bills (rent, salaries, subscriptions) | recurring rent monthly bill subscription
money_recurring_create | Add a regular bill (rent, internet, AMC) | recurring rent monthly bill subscription new
money_recurring_partial_update | Change a regular bill | recurring rent monthly bill
money_recurring_pay_create | Pay a regular bill (rent, electricity) | recurring rent paid pay monthly bill
money_recurring_status_retrieve | Regular bills due and overdue | recurring due overdue rent
orders_list | Find bills by number, day or status | bill order invoice sale receipt
orders_create | Make a bill and take payment (checkout) | bill order sale checkout payment
orders_retrieve | One bill with its lines and payments | bill order invoice
orders_email_bill_create | Email a bill to the customer | bill email send invoice
orders_send_bill_create | Send a bill to the customer on WhatsApp | bill whatsapp send invoice
orders_send_to_kitchen_create | Send an open bill to the kitchen (KOT) | kot kitchen
orders_refund_create | Refund a bill: all of it (full), an amount, or some lines | refund return money back full whole
orders_void_create | Void (cancel) a bill | void cancel bill delete mistake wrong
orders_amount_create | Make a bill for an amount (invoice) for a customer or company | bill invoice amount custom company buyer gstin b2b tax rupees
orders_partial_update | Change a held (open) bill: amount, GST (add or included), quantity, lines, buyer | bill change amount gst add included without edit quantity remove line buyer gstin make
orders_pay_create | Take payment for a held (open) bill: cash, UPI, card or udhaar | bill pay paid payment settle collect cash upi card udhaar received
orders_open_list | Pending bills: held (open) bills not paid yet | bill pending open held unpaid due draft running
orders_details_retrieve | One bill's details: lines, total, GST, buyer, payments and UPI QR status | bill detail lines gst total payment upi qr status
sales_transactions_list | Last transactions: latest payments and UPI QRs with their status | transaction payment last latest recent upi cash card status received
people_board_list | Attendance for a day: who is in, late, absent or on leave | attendance present absent late who came
people_clock_retrieve | My clock-in status today | attendance clock
people_clock_create | Clock yourself in or out | attendance clock punch check in out present
people_leave_list | Leave requests | leave holiday chutti off absent request
people_leave_create | Ask for leave | leave holiday chutti off request apply
people_leave_types_balances_list | Leave balances | leave balance remaining
people_leave_approve_create | Approve a leave request | leave holiday chutti approve accept sanction
people_leave_reject_create | Reject a leave request | leave holiday chutti reject decline deny
people_leave_cancel_create | Cancel a leave request | leave cancel withdraw
people_pay_list | How each person is paid | salary wage pay rate
people_pay_update | Set how someone is paid (monthly salary or per hour) | salary wage pay rate hike increment
people_pay_destroy | Remove someone's pay set-up | salary wage pay
people_payroll_retrieve | This month's salaries from attendance | salary payroll wages
people_payroll_create | Pay this month's salaries (into expenses) | salary payroll wages pay staff
people_shifts_list | The rota: shifts this week | shift rota roster duty schedule timing
people_shifts_create | Add a shift to the rota | shift rota roster duty schedule timing
people_shifts_partial_update | Change a shift | shift rota roster duty timing
people_shifts_destroy | Remove a shift | shift rota roster delete
refunds_list | Refunds waiting for approval | refund pending
refunds_approve_create | Approve a refund | refund approve
refunds_reject_create | Reject a refund | refund reject
reports_retrieve | Reports: day, items, GST, money, customers, floor, a date range | report sales gst
resources_list | Tables, chairs and rooms with their status | table chair room seat
resources_create | Add a table, chair or room | table chair room seat new
resources_partial_update | Change a table (name, seats, floor) | table chair room seat rename
resources_guests_create | Change how many guests are at a table | table guests covers people
resources_join_create | Join two tables for a bigger group | table join merge combine
resources_move_create | Move a party and their bill to another table | table move shift transfer
resources_seat_create | Seat guests at a table | table seat guests walk in party
resources_transition_create | Change a table's status: ready (cleaned), in use, needs cleaning | table mark clean cleaned ready free dirty status
resources_unjoin_create | Separate joined tables | table unjoin split separate
resources_board_retrieve | The floor now: who sits where | table floor board
roles_list | Roles | role permission
roles_modules_create | Make a new role | role permission
roles_modules_update | Change what a role can do | role permission access
roles_modules_destroy | Remove a role nobody has | role delete
sales_quote_create | Price a cart without saving it | price quote total
sales_settings_partial_update | Change billing settings (payment methods, WhatsApp bills, service charge, discounts) | billing settings
sales_staff_list | Staff who can be picked on a bill line | staff served
tasks_list | Today's tasks and checklists | task todo to-do checklist
tasks_create | Add a task | task todo to-do reminder job work
tasks_progress_create | Tick off items on a task or checklist | task todo done complete tick
tasks_sign_off_create | Sign off a checklist | checklist sign off
tasks_score_retrieve | How well checklists were kept | checklist score
whatsapp_retrieve | WhatsApp link status | whatsapp
whatsapp_test_create | Send a test WhatsApp message | whatsapp test
"""
CURATED = {}
for _line in CURATED_TEXT.strip().splitlines():
    _id, _title, _words = (p.strip() for p in _line.split("|"))
    CURATED[_id] = (_title, _words)

# Words people use, and what they mean in the app.
SYNONYMS = {
    "udhaar": "credit khata dues collect", "udhar": "udhaar credit khata", "khata": "udhaar credit ledger",
    "credit": "udhaar khata", "dues": "udhaar owe", "bill": "order invoice receipt", "invoice": "bill purchase",
    "kot": "kitchen ticket", "kitchen": "kot ticket", "staff": "member team employee worker",
    "employee": "staff member", "worker": "staff member", "waiter": "staff member", "team": "staff member",
    "attendance": "clock board present", "present": "attendance clock", "punch": "clock attendance",
    "leave": "holiday chutti off", "chutti": "leave holiday", "holiday": "leave", "off": "leave",
    "salary": "pay payroll wage", "wage": "salary pay", "payroll": "salary pay",
    "supplier": "vendor wholesaler", "vendor": "supplier", "wholesaler": "supplier", "distributor": "supplier",
    "stock": "inventory ingredient", "ingredient": "stock", "inventory": "stock",
    "offer": "discount coupon code promo", "discount": "offer coupon", "coupon": "offer discount code",
    "campaign": "broadcast message whatsapp", "broadcast": "campaign",
    "table": "resource seat", "menu": "item dish catalog", "dish": "menu item", "item": "menu",
    "price": "rate cost", "rate": "price", "mrp": "price",
    "expense": "kharcha spent cost", "kharcha": "expense", "spent": "expense paid", "paid": "pay expense",
    "purchase": "bought buy goods", "bought": "purchase buy", "buy": "purchase", "goods": "purchase stock",
    "maal": "goods stock purchase", "task": "todo reminder", "todo": "task", "reminder": "task",
    "rota": "shift roster", "roster": "shift rota", "shift": "rota roster duty", "duty": "shift",
    "customer": "client guest regular", "client": "customer", "guest": "customer table",
    "refund": "return money back", "cancel": "void", "void": "cancel", "delete": "remove", "remove": "delete",
    "clean": "ready status", "cleaned": "ready", "ready": "status clean", "dirty": "cleaning status",
    "outlet": "location branch", "branch": "outlet location", "galla": "cash drawer", "cash": "drawer",
    "points": "loyalty", "loyalty": "points", "waste": "wastage", "spoiled": "wastage", "count": "stock",
    "dosa": "menu item", "idli": "menu item", "coffee": "menu item", "chai": "menu item", "tea": "menu item",
    "biryani": "menu item", "thali": "menu item", "juice": "menu item",
}

CREATE = {"add", "new", "create", "record", "register", "enter", "log", "make", "start", "put"}
UPDATE = {"change", "update", "edit", "set", "rename", "modify", "increase", "decrease", "raise", "lower", "reduce",
          "correct", "fix", "hike"}
DELETE = {"remove", "delete", "drop"}
# Doing words that name an action of their own (clock in, mark ready, approve, collect...).
DOING = {"clock", "punch", "mark", "pay", "collect", "approve", "reject", "void", "refund", "cancel", "send", "receive",
         "seat", "move", "join", "post", "reverse", "finish", "advance", "sign", "tick", "settle", "accept",
         "decline", "write", "turn", "switch", "suspend", "transfer", "assign"}
READ = {"show", "list", "find", "see", "who", "what", "how", "check", "look", "view", "search", "which", "many",
        "much", "tell"}
STOP = {"a", "an", "the", "to", "for", "of", "in", "on", "at", "and", "or", "please", "pls", "my", "me", "i", "is",
        "it", "this", "that", "with", "from", "by", "can", "you", "we", "our", "be", "do", "does", "did", "want",
        "need", "would", "like", "now", "today", "some", "any", "all", "as", "his", "her", "their", "its", "ji",
        "rs", "rupees", "s"}


def _stem(word: str) -> str:
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 4 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w


def _terms(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9&]+", (text or "").lower().replace("-", " ").replace("_", " "))
            if w not in STOP and not w.isdigit()]


_lock = threading.Lock()
_registry: dict | None = None
_excluded: list | None = None


def registry() -> dict[str, Op]:
    """Every operation Vidhura may use, by operation id. Built once per process from the API schema."""
    global _registry, _excluded
    if _registry is None:
        with _lock:
            if _registry is None:
                _registry, _excluded = _build()
    return _registry


def excluded() -> list[tuple[str, str, str, str]]:
    """(operation id, method, path, why) for every operation left out."""
    registry()
    return list(_excluded or [])


def _build() -> tuple[dict, list]:
    from django.urls import Resolver404, resolve
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    comps = schema.get("components", {}).get("schemas", {})
    ops, left_out = {}, []
    for path, item in schema.get("paths", {}).items():
        present = {m for m in item if m in METHODS}
        for method, spec in item.items():
            if method not in METHODS:
                continue
            op_id = spec.get("operationId", f"{method}_{path}")
            why = next((rule[1] for rule in EXCLUDE if re.search(rule[0], path)
                        and (len(rule) < 3 or method in rule[2])), None) or EXCLUDE_IDS.get(op_id)
            if why is None and method == "put" and "patch" in present:
                why = "the PATCH form of the same change is used"
            content = (spec.get("requestBody") or {}).get("content") or {}
            if why is None and content and "application/json" not in content:
                why = "a file upload (can't be spoken)"
            ok = next((r for code, r in (spec.get("responses") or {}).items() if str(code).startswith("2")), None)
            if why is None and method == "get" and ok and ok.get("content") and "application/json" not in ok["content"]:
                why = "a file download"
            try:
                match = resolve(re.sub(r"\{[^}]+\}", SAMPLE_ID, path))
            except Resolver404:
                match = None
            cls = (getattr(match.func, "cls", None) or getattr(match.func, "view_class", None)) if match else None
            if why is None and cls is None:
                why = "no view found"
            if why is None and getattr(cls, "tenant_required", True) is False:
                why = "not inside a business"
            action = (getattr(match.func, "actions", None) or {}).get(method) if match else None
            perm = _perm_of(cls, action, method)
            if why is None and perm == DENY:
                why = "nobody may use it"
            if why:
                left_out.append((op_id, method.upper(), path, why))
                continue
            ops[op_id] = _op(op_id, method, path, spec, comps, cls, action, perm)
    return ops, left_out


def _perm_of(cls, action, method):
    perms = getattr(cls, "perms", {})
    if perms is None:
        return None
    if action and action in perms:
        return perms[action]
    return perms.get("read" if method == "get" else "write", DENY)


def _first_sentence(text: str) -> str:
    text = " ".join((text or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return (m.group(1) if m else text)[:160]


def _segments(path: str) -> list[str]:
    return [s for s in path.strip("/").split("/")[1:] if s and not s.startswith("{")]


def _singular(word: str) -> str:
    w = word.replace("-", " ")
    if w.endswith("ies"):
        return w[:-3] + "y"
    if w.endswith(("sses", "ches", "shes")):
        return w[:-2]
    return w[:-1] if w.endswith("s") and not w.endswith("ss") else w


def _op(op_id, method, path, spec, comps, cls, action, perm) -> Op:
    params = tuple(re.findall(r"\{([^}]+)\}", path))
    segs = _segments(path)
    module = MODULES.get(segs[0] if segs else "", segs[0] if segs else "app")
    method_u = method.upper()
    # The custom action is the path's last word after an id (or a known action on a list, e.g. lookup).
    std = {None, "list", "retrieve", "create", "update", "partial_update", "destroy"}
    act_name = action if action not in std else ""
    if not act_name and params and not path.rstrip("/").endswith("}"):
        act_name = path.rstrip("/").rsplit("/", 1)[-1]
    kind = ("read" if method_u == "GET" else "destroy" if method_u == "DELETE"
            else "update" if method_u in ("PUT", "PATCH") and not act_name
            else "create" if not act_name or act_name == "create" else "action")
    if method_u == "POST" and not act_name and not params:
        kind = "create"
    handler = getattr(cls, action or method, None) if cls else None
    own_doc = handler is not None and not (getattr(handler, "__module__", "") or "").startswith("rest_framework")
    about = (_first_sentence(handler.__doc__ or "") if own_doc else "") or _first_sentence(
        "" if (cls.__module__ or "").startswith("rest_framework") else cls.__doc__ or "")
    nouns = [s for s in segs if s != act_name] or segs
    noun = _singular(nouns[-1]) if nouns else "record"
    generic = {"read": f"Show {noun}" if params else f"List {noun}s", "create": f"Add a {noun}",
               "update": f"Change a {noun}", "destroy": f"Remove a {noun}",
               "action": f"{act_name.replace('-', ' ').replace('_', ' ').capitalize()} ({noun})"}[kind]
    title, extra = CURATED.get(op_id, (generic, ""))
    body = ((spec.get("requestBody") or {}).get("content") or {}).get("application/json", {}).get("schema")
    fields = _fields(_resolve(body, comps), comps, 0) if body else ()
    read_only = _read_only(body, comps, fields, spec)
    query = tuple(Field(p["name"], _type_of(p.get("schema", {}), comps), bool(p.get("required")),
                        tuple(e for e in _resolve(p.get("schema", {}), comps).get("enum", []) if e not in (None, "")),
                        help=_help(p.get("description", "")))
                  for p in spec.get("parameters", []) if p.get("in") == "query")
    words: dict[str, float] = {}

    def add(text, weight):
        for t in _terms(text):
            words[t] = max(words.get(t, 0), weight)

    add(" ".join(f.name for f in fields), 0.5)
    add(about, 1)
    add(module, 1.5)
    add(" ".join(segs), 2)
    add(extra, 2.5)
    add(title, 3)
    return Op(id=op_id, method=method_u, path=path, params=params, module=module, title=title, about=about,
              fields=fields, query=query, perm=perm, pin=bool(getattr(cls, "pin_allowed", False)),
              sends=SENDS.get(op_id, ""), money=op_id in MONEY, kind=kind,
              action=" ".join(_terms(act_name)), words=words, replaces=method_u == "PUT", read_only=read_only)


def _read_only(body, comps, fields, spec=None) -> tuple:
    """Names the record has but a change can't send (the request schema leaves them out; its twin, or the record the
    change answers with, has them)."""
    ref = str((body or {}).get("$ref") or "").rsplit("/", 1)[-1]
    twin = comps.get(ref[:-7], {}) if ref.endswith("Request") else _resolve(body, comps)
    if not twin.get("properties") and spec:
        ok = next((r for code, r in (spec.get("responses") or {}).items() if str(code).startswith("2")), None) or {}
        twin = _resolve(((ok.get("content") or {}).get("application/json") or {}).get("schema"), comps)
    sendable = {f.name for f in fields}
    return tuple(n for n, p in (twin.get("properties") or {}).items()
                 if n not in sendable and _resolve(p, comps).get("readOnly"))


def _resolve(node, comps, depth=0):
    while isinstance(node, dict) and "$ref" in node and depth < 8:
        ref = comps.get(node["$ref"].rsplit("/", 1)[-1], {})
        node = {**ref, **{k: v for k, v in node.items() if k != "$ref"}}
        depth += 1
    return node or {}


def _help(text: str) -> str:
    text = re.split(r"(?:^|\n)\s*\* `", text or "")[0]  # drop spectacular's enum listing
    text = re.sub(r",? in paise\b", "", " ".join(text.split()))
    return text[:100]


def _type_of(node, comps) -> str:
    node = _resolve(node, comps)
    fmt = node.get("format", "")
    if fmt in ("uuid", "date", "decimal"):
        return fmt
    if fmt == "date-time":
        return "datetime"
    if node.get("type"):
        return node["type"]
    for key in ("allOf", "oneOf", "anyOf"):
        for part in node.get(key, []):
            part = _resolve(part, comps)
            if part.get("type") and part.get("type") != "null" and part.get("enum") != [None]:
                return _type_of(part, comps)
    return "string"


def _enum_of(node, comps) -> tuple:
    node = _resolve(node, comps)
    found = list(node.get("enum", []))
    for key in ("allOf", "oneOf", "anyOf"):
        for part in node.get(key, []):
            found += _resolve(part, comps).get("enum", [])
    return tuple(dict.fromkeys(e for e in found if e not in (None, "")))


def _fields(node, comps, depth) -> tuple:
    out = []
    required = set(node.get("required", []))
    for name, raw in (node.get("properties") or {}).items():
        prop = _resolve(raw, comps)
        if prop.get("readOnly"):
            continue
        t = _type_of(prop, comps)
        items, item_type = (), ""
        if t == "array":
            inner = _resolve(prop.get("items", {}), comps)
            if inner.get("properties") and depth < 2:
                items, item_type = _fields(inner, comps, depth + 1), "object"
            else:
                item_type = _type_of(inner, comps) if inner else "string"
        elif t == "object" and prop.get("properties") and depth < 2:
            items = _fields(prop, comps, depth + 1)
        out.append(Field(name, t, name in required, _enum_of(prop, comps), bool(prop.get("nullable")),
                         _help(prop.get("description", "")), items, item_type,
                         json.dumps(prop["default"], ensure_ascii=False) if "default" in prop else ""))
    return tuple(out)


# ---- who may do what -----------------------------------------------------------------------------------------------

def _perms(membership) -> frozenset:
    from access.policy import effective_permissions
    from tenancy.services import enabled_modules

    return effective_permissions(membership.role.permissions, enabled_modules())


def _allowed(op: Op, perms) -> bool:
    if _scope() == "pin" and not op.pin:
        return False
    if op.perm is None:
        return True
    if isinstance(op.perm, tuple | list):
        return any(p in perms for p in op.perm)
    return op.perm in perms


# ---- finding operations --------------------------------------------------------------------------------------------

def search(query: str, perms=None, limit: int = MAX_FOUND) -> list[tuple[float, Op]]:
    """The operations that best match what the person said, best first (only those they may use, if perms given)."""
    raw = [w for w in re.findall(r"[a-z0-9&]+", (query or "").lower())]
    words = set(raw)
    terms = {t: 1.0 for t in _terms(query)}
    for w in list(words):
        for syn in _terms(SYNONYMS.get(w, "")):
            terms.setdefault(syn, 0.6)
    create, update = bool(words & CREATE), bool(words & UPDATE)
    delete, read = bool(words & DELETE), bool(words & READ)
    acting = create or update or delete or bool(words & DOING)
    scored = []
    for op in registry().values():
        if perms is not None and not _allowed(op, perms):
            continue
        s = 0.0
        for t, w in terms.items():
            s += op.words.get(t, 0) * w
        if s <= 0:
            continue
        if op.action and set(op.action.split()) & {t for t, w in terms.items() if w == 1.0}:
            s += 3
        if create and op.kind == "create":
            s += 2.5
        if update and op.kind == "update":
            s += 2.5
        if delete and op.kind == "destroy":
            s += 2.5
        if read and op.kind == "read":
            s += 2
        if acting and not read and op.kind == "read":
            s -= 2
        if not acting and not read and op.kind == "read":
            s += 0.5  # no doing word: more likely a question
        if not acting and op.money:
            s -= 1
        s -= len(op.path) / 1000  # a shorter path wins a tie
        scored.append((round(s, 3), op))
    scored.sort(key=lambda x: -x[0])
    return scored[:limit]


def _money_name(name: str) -> str:
    return name[:-6] + "_rupees" if name.endswith("_paise") else name


# Where the id for a reference input comes from (by input name; categories differ by module).
ID_READS = {
    "location": "locations_list", "location_ids": "locations_list", "supplier": "inventory_suppliers_list",
    "stock_item": "inventory_items_list", "membership": "members_list", "member": "members_list",
    "assignee_member": "members_list", "staff": "members_list", "served_by": "members_list",
    "customer": "customers_list", "item": "catalog_items_list", "items": "catalog_items_list",
    "resource": "resources_list", "table": "resources_list", "floor": "floors_list", "role_id": "roles_list",
    "offer": "marketing_offers_list", "leave_type": "people_leave_types_list", "checklist": "checklists_list",
}
CATEGORY_READS = {"money": "money_categories_list", "menu": "catalog_categories_list"}
# (operation id, input) -> what to tell the model, where the schema alone would mislead it.
FIELD_HINTS = {
    ("orders_refund_create", "full"): "for a full refund pass full=true; for part pass amount_rupees; by line pass "
                                      "lines (one of the three)",
    ("orders_refund_create", "amount_paise"): "only for a part refund; for a full refund pass full=true instead",
    ("tasks_progress_create", "items"): "this task's own item ids, from read tasks_list (each task lists its items "
                                        "with ids); not menu items",
    ("tasks_progress_create", "all_done"): "true when the person says the whole task is done: ticks every item left "
                                           "and finishes it (items needing a proof photo must have it first)",
    ("people_leave_create", "membership"): "the team member it is for (find it with read members_list); leave out "
                                           "when it is for the person speaking",
}


def _id_read(name: str, module: str) -> str:
    if name == "category":
        return CATEGORY_READS.get(module, "")
    if name == "order":
        return "inventory_orders_list" if module == "stock" else "orders_list"
    return ID_READS.get(name, "")


def _own_children(f: Field, op: Op | None) -> str:
    """'the ids of this task's own items (read tasks_list)': a list of {id, ...} on a record's own path is that
    record's children, never a menu item or another list."""
    if op is None or not op.params or f.type != "array" or not any(s.name == "id" for s in f.items):
        return ""
    before = op.path.split("{" + op.params[-1] + "}")[0].strip("/").split("/")
    noun = _singular(before[-1]) if before else "record"
    source = _list_op_for(op, op.params[-1])
    new = "" if next(s for s in f.items if s.name == "id").required else "; a new one has no id"
    return (f"this {noun}'s own {f.name.replace('_', ' ')}: each id comes from the {noun} itself"
            + (f" (read {source}: each {noun} lists them)" if source else " (read it first)")
            + f", not from another list{new}")


def _describe_field(f: Field, module: str = "", op: Op | None = None) -> str:
    t = "number (₹)" if f.name.endswith("_paise") else {"uuid": "id", "datetime": "date-time YYYY-MM-DDTHH:MM",
                                                        "date": "date YYYY-MM-DD"}.get(f.type, f.type)
    bits = [t + (", required" if f.required else "")]
    if f.required and f.type == "date":
        bits.append("today if left out (don't ask)")  # prepare fills it (see _defaults)
    curated = FIELD_HINTS.get((op.id, f.name)) if op is not None else None
    own = "" if curated else _own_children(f, op)
    source = _id_read(f.name, module) if f.type in ("uuid", "array") or f.name.endswith("_id") else ""
    if curated:
        bits.append(curated)
    elif own:
        bits.append(own)
    elif f.name == "location" and f.type == "uuid":
        bits.append("leave it out for this outlet (it is filled in); only for another outlet find it with read "
                    "locations_list")
    elif source and source in registry():
        bits.append(f"find it with read {source}")
    if f.enum:
        bits.append("one of " + "/".join(str(e) for e in f.enum[:12]))
    if f.items:
        def sub(s: Field) -> str:
            if s.name.endswith("_paise"):
                return "number (₹)"
            src = _id_read(s.name, module) if s.type == "uuid" else ""
            return f"id from {src}" if src else s.type

        bits.append("each: {" + ", ".join(f"{_money_name(s.name)}{'*' if s.required else ''}: {sub(s)}"
                                         for s in f.items[:10]) + "}")
    elif f.type == "array" and f.item_type:
        bits.append(f"list of {f.item_type}")
    if f.default not in ("", "null", '""', "[]", "{}"):
        bits.append(f"optional, default {f.default}")
    if f.help and not curated:
        bits.append(f.help)
    return "; ".join(bits)


def _list_op_for(op: Op, param: str) -> str:
    """The read that finds ids for a path parameter."""
    reg = registry()
    head = op.path.split("{" + param + "}")[0]
    for cand in reg.values():
        if cand.method == "GET" and cand.path == head and not cand.params:
            return cand.id
    base = param.replace("_id", "").replace("pk", "")
    for guess in (f"{base}s_list", f"catalog_{base}s_list", f"{base}_list"):
        if guess in reg:
            return guess
    return ""


def describe(op: Op) -> dict:
    out = {"operation_id": op.id, "does": op.title, "module": op.module,
           "kind": "read" if op.kind == "read" else "change"}
    if op.about and op.about.lower() != op.title.lower():
        out["about"] = op.about
    if op.params:
        out["path_params"] = {p: f"id: find it with read {_list_op_for(op, p) or 'on a list'}" for p in op.params}
    if op.kind == "read":
        if op.query:
            out["query"] = {q.name: _describe_field(q) for q in op.query}
    else:
        out["inputs"] = {_money_name(f.name): _describe_field(f, op.module, op) for f in op.fields[:24]}
        if op.replaces:
            out["note"] = "Replaces the whole record: read it first and send every field."
    if op.sends:
        out["sends_messages"] = op.sends
    if op.money:
        out["money"] = True
    return out


def find_operations(query: str, membership) -> dict:
    perms = _perms(membership)
    found = search(query, perms)
    if not found:
        return {"operations": [], "note": "Nothing in the app matches that. Ask what they mean, in other words."}
    out = {"operations": [describe(op) for _, op in found]}
    best_all = search(query, None, 1)
    if best_all and best_all[0][0] > found[0][0] + 2:
        out["not_allowed"] = f"Your role can't: {best_all[0][1].title}."
    out["next"] = ("Use read to find ids by name, then prepare_operation. Ask for any required input you don't have.")
    return out


# ---- calling the app as the person ---------------------------------------------------------------------------------

def _call(membership, method: str, path: str, body=None, query: dict | None = None,
          key: str = "") -> tuple[int, object]:
    """One of the app's own endpoints, as this person: the same permissions, rules and audit as the screen."""
    from django.urls import Resolver404, resolve
    from rest_framework.test import APIRequestFactory, force_authenticate

    factory = APIRequestFactory()
    headers = {"HTTP_X_TENANT_ID": str(membership.tenant_id)}
    if key:
        headers["HTTP_IDEMPOTENCY_KEY"] = key
    url = path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    if method == "GET":
        req = factory.get(url, **headers)
    else:
        req = factory.generic(method, url, json.dumps(body if body is not None else {}),
                              content_type="application/json", **headers)
    bound = _session.get()
    user = membership.user
    token = bound[1] if bound and bound[0] == user.id else None
    force_authenticate(req, user=user, token=token)
    try:
        match = resolve(path)
    except Resolver404:
        return 404, {"detail": "That isn't in the app."}
    try:
        with transaction.atomic():  # a refused change rolls back only itself
            resp = match.func(req, *match.args, **match.kwargs)
            if resp.status_code >= 400:
                transaction.set_rollback(True)
    except IntegrityError:
        return 400, {"detail": "Something with this name already exists (it may be hidden). Use another name."}
    if hasattr(resp, "render"):
        resp.render()
    try:
        payload = json.loads(resp.content or b"{}")
    except ValueError:
        payload = {}
    return resp.status_code, payload


def _words(out, status: int = 400) -> str:
    """The app's refusal, in plain words: 'phone: Enter a valid phone number.'"""
    def first(v, key=""):
        if isinstance(v, dict):
            parts = []
            for k, sub in v.items():
                msg = first(sub, k)
                if msg:
                    parts.append(msg)
            return " ".join(parts[:3])
        if isinstance(v, list):
            msgs = [first(x, key) for x in v[:2]]
            return " ".join(m for m in msgs if m)
        text = str(v).strip()
        if not text:
            return ""
        # A refusal already said as a whole sentence about the bill needs no field name in front ("gst: ...").
        if key and key not in ("detail", "non_field_errors", "code", "gst", "payments", "lines"):
            return f"{_money_name(key).replace('_', ' ')}: {text}"
        return "" if key == "code" else text
    msg = first(out)[:280]
    if msg:
        return msg
    return {403: "Your role doesn't allow this.", 404: "That record isn't there any more."}.get(
        status, "The app refused that.")


# ---- reading -------------------------------------------------------------------------------------------------------

BLOB = re.compile(r"(photo|image|qr|svg|html|selfie|token|secret|signature|_url$|^url$|link|thumbnail|file|avatar|"
                  r"logo|history|evidence|payload|raw|prompt|body_text|message_text|receipt$|password|hash)", re.I)
NOISE = re.compile(r"^(position|latitude|longitude|timezone|state_code|hsn_code|consent_source|cleanup_minutes|"
                   r"seconds_in_status|status_since|is_open_price|inclusive|pack_size|warn_level|suggested_par|"
                   r"unrecorded|delivery_days|order_cutoff|gross_paise|taxable_paise|cgst_paise|sgst_paise|igst_paise|"
                   r"channel|has_phone|has_pin)$|(?<!due)(?<!paid)_at$")
FIRST_KEYS = ("id", "name", "title", "bill_number", "number", "code", "phone", "status", "kind", "role", "user",
              "date", "day", "start", "end", "start_date", "end_date", "member_name", "customer_name", "resource_name",
              "location_name", "total_paise", "price_paise", "amount_paise", "balance_paise", "udhaar_paise", "qty",
              "unit")


def _scalar(key: str, v):
    if isinstance(v, str):
        return v if len(v) <= 80 else v[:77] + "…"
    if key.endswith("_paise") and isinstance(v, int | float):
        return round(v / 100) if abs(v) >= 10000 else round(v / 100, 2)
    return v


def _trim(value, depth: int = 0, keys: int = 12):
    if isinstance(value, list):
        return [_trim(v, depth + 1, keys) for v in value[:MAX_ROWS]]
    if not isinstance(value, dict):
        return _scalar("", value)
    ordered = sorted(value.items(), key=lambda kv: FIRST_KEYS.index(kv[0]) if kv[0] in FIRST_KEYS else 99)
    out = {}
    for k, v in ordered:
        if len(out) >= keys:
            break
        if BLOB.search(k) or (depth and NOISE.search(k)):
            continue
        name = _money_name(k)
        if v is None or v == "" or v == [] or v == {}:
            continue
        if isinstance(v, dict):
            label = next((v.get(x) for x in ("name", "title", "bill_number", "label") if v.get(x)), None)
            if label is not None:
                out[k] = _scalar(k, label)
            elif depth < 1:
                out[k] = _trim(v, depth + 1, 8)
        elif isinstance(v, list):
            if v and all(not isinstance(x, dict | list) for x in v):
                out[k] = [_scalar(k, x) for x in v[:6]]
            elif depth < 1:
                out[k] = [_trim(x, depth + 2, 6) for x in v[:4]] + ([f"…{len(v) - 4} more"] if len(v) > 4 else [])
            else:
                out[k] = f"{len(v)} entries"
        else:
            out[name] = _scalar(k, v)
    return out


def _flat_text(row) -> str:
    if isinstance(row, dict):
        return " ".join(_flat_text(v) for v in row.values())
    if isinstance(row, list):
        return " ".join(_flat_text(v) for v in row)
    return str(row).lower() if row is not None else ""


def _fill_path(op: Op, path_params: dict) -> tuple[str, str]:
    """The concrete path, or an error in words."""
    path = op.path
    for p in op.params:
        value = str((path_params or {}).get(p) or "").strip()
        if not value:
            return "", f"It needs {p}: find it with read {_list_op_for(op, p) or 'first'}."
        if p in ("id", "pk") or p.endswith("_id"):
            try:
                value = str(uuid.UUID(value))
            except ValueError:
                return "", (f"{p} must be the record's id (a UUID from read), not '{value[:40]}'. "
                            f"Find it with read {_list_op_for(op, p) or 'first'}.")
        path = path.replace("{" + p + "}", urllib.parse.quote(value, safe=""))
    return path, ""


def read(args: dict, membership, created: list | None = None) -> dict:
    from . import bills

    op = registry().get(str(args.get("operation_id") or ""))
    if op is None:
        return {"error": "No such operation. Call find_operations first."}
    if op.method != "GET":
        return {"error": f"{op.id} changes things: use prepare_operation, and ask first."}
    if not _allowed(op, _perms(membership)):
        return {"error": "Your role can't see this."}
    # "The bill", "the latest bill", "bill 42": the real id (Focus sends the bill card in front as _focus_bill).
    path_params = bills.resolve(op, dict(args.get("path_params") or {}), membership, str(args.get("_focus_bill") or ""))
    path, problem = _fill_path(op, path_params)
    if problem:
        return {"error": problem}
    known = {q.name for q in op.query}
    query = bills.fill_order(op, dict(args.get("query") or {}), membership, str(args.get("_focus_bill") or ""))
    query = {k: v for k, v in query.items() if v not in (None, "")}
    for alias, name in QUERY_ALIASES:  # "day" for a read that takes "date", and the like
        if alias in query and alias not in known and name in known and name not in query:
            query[name] = query.pop(alias)
    unknown = sorted(k for k in query if k not in known)
    if unknown:
        takes = "; ".join(f"{q.name} ({_describe_field(q)})" for q in op.query) or "no filters"
        return {"error": f"{op.id} doesn't take {', '.join(unknown)}. It takes: {takes}"[:600],
                "note": "Read again with only these (use match for names)."}
    note = ""
    if "location" in query and str(query["location"]).strip().lower() in THIS_OUTLET:
        query["location"], note = _this_outlet(membership, str(args.get("_focus_outlet") or ""))
        if not query["location"]:
            query.pop("location")
    status, out = _call(membership, "GET", path, query=query)
    if status >= 400:
        return {"error": _words(out, status)}
    bills.card_for_read(op, out, created)  # a bill's details, pending bills, last transactions: shown as a card
    rows = out.get("results") if isinstance(out, dict) and isinstance(out.get("results"), list) else out
    match = [w for w in re.findall(r"\w+", str(args.get("match") or "").lower()) if len(w) > 1 or w.isdigit()]
    if isinstance(rows, list):
        total = len(rows)
        if match:
            # Words match at the start of a word ("ravi" finds Ravi Kumar); numbers match whole ("3" isn't "13").
            pats = [re.compile(rf"\b{re.escape(w)}\b" if w.isdigit() else rf"\b{re.escape(w)}") for w in match]
            texts = [_flat_text(r) for r in rows]
            hits = [r for r, t in zip(rows, texts, strict=True) if all(p.search(t) for p in pats)]
            partial = not hits
            if partial:
                hits = [r for r, t in zip(rows, texts, strict=True) if any(p.search(t) for p in pats)]
            rows = hits
        shown = rows[:MAX_ROWS]
        result = {"rows": [_trim(r, 1) for r in shown], "found": len(rows), "total": total}
        if len(rows) > MAX_ROWS:
            result["note"] = f"Showing {MAX_ROWS} of {len(rows)}. Narrow it with match or a query."
        if match and not rows:
            result["note"] = "Nothing matched. Try fewer or other words."
        elif match and partial:
            result["note"] = "No row had every word; these match some of them. Check with the person."
    else:
        result = {"data": _trim(out)}
    text = json.dumps(result, ensure_ascii=False, default=str)
    while len(text) > 4000 and result.get("rows"):
        result["rows"] = result["rows"][:-1]
        result["note"] = "Cut short: narrow it with match."
        text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) > 4000 and isinstance(result.get("data"), dict):
        result["data"] = {k: v for k, v in result["data"].items() if not isinstance(v, list | dict)}
        result["note"] = "Cut short: only the main figures."
    bills.note_for_read(op, result, out)
    if note:
        result["note"] = (result.get("note", "") + " " + note).strip()
    return result


# Query inputs said under another name: (said, the read's own name).
QUERY_ALIASES = (("day", "date"), ("on", "date"), ("member", "membership"), ("staff", "membership"),
                 ("outlet", "location"), ("search", "q"), ("name", "q"))
THIS_OUTLET = {"this", "current", "here", "this outlet", "current outlet", "my outlet", "this branch", "this shop"}


def _this_outlet(membership, here: str = "") -> tuple[str, str]:
    """'This outlet': the one Focus works in, else the person's only outlet; else every outlet, and say so."""
    from tenancy.models import Location

    outlets = Location.objects.filter(is_active=True)
    if not membership.all_locations:
        outlets = outlets.filter(id__in=membership.location_ids())
    try:
        here = str(uuid.UUID(here)) if here else ""
    except ValueError:
        here = ""  # a bad outlet from the screen is just not used
    if here and outlets.filter(id=here).exists():
        return here, ""
    ids = list(outlets.values_list("id", flat=True)[:2])
    if len(ids) == 1:
        return str(ids[0]), ""
    return "", "Showing every outlet: which one 'this' means isn't known (name the outlet to narrow it)."


# ---- preparing a change --------------------------------------------------------------------------------------------

def _coerce(f: Field, value, errors: list, prefix: str = "", ignored: list | None = None):
    name = prefix + _money_name(f.name)
    if value is None:
        if not f.nullable and f.required:
            errors.append(f"{name} is needed")
        return None
    t = f.type
    try:
        if f.enum:
            text = str(value).strip()
            pick = next((e for e in f.enum if str(e).lower() == text.lower()), None) or next(
                (e for e in f.enum if str(e).lower() == text.lower().replace(" ", "_").replace("-", "_")), None)
            if pick is None:
                errors.append(f"{name} must be one of {', '.join(str(e) for e in f.enum[:12])}")
                return value
            return pick
        if t == "integer":
            if isinstance(value, bool):
                raise ValueError
            return int(round(float(str(value).replace(",", ""))))
        if t in ("number", "decimal"):
            n = float(str(value).replace(",", ""))
            return str(n) if t == "decimal" else n
        if t == "boolean":
            if isinstance(value, bool):
                return value
            text = str(value).strip().lower()
            if text in ("true", "yes", "1", "haan", "on"):
                return True
            if text in ("false", "no", "0", "off", "nahi"):
                return False
            raise ValueError
        if t == "uuid":
            return str(uuid.UUID(str(value)))
        if t == "date":
            text = str(value).strip().lower()
            today = timezone.localdate()
            named = {"today": today, "tomorrow": today + timedelta(days=1), "yesterday": today - timedelta(days=1)}
            if text in named:
                return named[text].isoformat()
            from datetime import date

            return date.fromisoformat(text[:10]).isoformat()
        if t == "array":
            if not isinstance(value, list):
                value = [value]
            if f.items:
                return [_object(f.items, v if isinstance(v, dict) else {}, errors, f"{name}[{i}].", partial=False,
                                ignored=ignored) for i, v in enumerate(value)]
            return value
        if t == "object" and f.items:
            return _object(f.items, value if isinstance(value, dict) else {}, errors, f"{name}.", partial=False,
                           ignored=ignored)
        if t == "string":
            return str(value)
    except (TypeError, ValueError):
        hint = {"uuid": "an id from read", "date": "a date YYYY-MM-DD", "integer": "a whole number",
                "number": "a number", "decimal": "a number", "boolean": "yes or no"}.get(t, t)
        errors.append(f"{name} must be {hint}")
        return value
    return value


def _object(fields: tuple, given: dict, errors: list, prefix: str = "", partial: bool = False,
            ignored: list | None = None) -> dict:
    by_name = {f.name: f for f in fields}
    out = {}
    for key, value in (given or {}).items():
        name = key
        if key not in by_name and key.endswith("_rupees") and key[:-7] + "_paise" in by_name:
            name = key[:-7] + "_paise"
            try:
                value = None if value is None else int(round(float(str(value).replace(",", "").replace("₹", "")) * 100))
            except ValueError:
                errors.append(f"{prefix}{key} must be a number of rupees")
                continue
        f = by_name.get(name)
        if f is None:
            # A name said next to an id inside a list ("item": id, "name": "Dosa") only labels it.
            if ignored is not None and not (prefix and key in LABEL_KEYS):
                ignored.append(prefix + key)
            continue
        out[name] = _coerce(f, value, errors, prefix, ignored)
    if not partial:
        missing = [prefix + _money_name(f.name) for f in fields if f.required and f.name not in out]
        if missing:
            errors.append("missing " + ", ".join(missing))
    return out


LABEL_KEYS = {"name", "label", "title", "item_name", "text"}

# What a field is called on the card.
LABELS = {
    "phone": "Phone", "name": "Name", "title": "Title", "note": "Note", "notes": "Notes", "reason": "Reason",
    "kind": "Type", "status": "Status", "location": "Outlet", "category": "Category", "qty": "Quantity",
    "amount_paise": "Amount", "price_paise": "Price", "gst_paise": "GST", "spent_on": "Date", "vendor": "Paid to",
    "credit_limit_paise": "Udhaar limit", "due_at": "Due", "role_id": "Role", "method": "Method",
    "paid_by": "Paid by", "valid_until": "Valid till", "min_bill_paise": "Minimum bill", "code": "Code",
    "value": "Value", "capacity": "Seats", "email": "Email", "supplier": "Supplier", "stock_item": "Stock item",
    "customer": "Customer", "item": "Item", "lines": "Items", "invoice_number": "Invoice number",
    "invoice_date": "Invoice date", "start": "Starts", "end": "Ends", "day": "Day", "date": "Date",
    "membership": "Person", "member": "Person", "assignee_member": "Who", "message": "Message",
    "audience": "Audience", "points": "Points", "is_active": "Active", "description": "Description",
    "tax_bp": "GST", "cost_paise": "Cost", "cost_per_unit_paise": "Cost per unit", "par_level": "Keep at least",
    "unit": "Unit", "to": "To", "guests": "Guests", "covers": "Guests", "birthday": "Birthday",
    "starts_on": "First due on", "frequency": "Every", "salary_paise": "Monthly salary",
    "hourly_paise": "Per hour", "start_date": "From", "end_date": "To", "leave_type": "Leave type",
    "channel": "Send by", "template": "Template", "bill": "Bill attached", "text": "Message", "subject": "Subject",
    "other_phones": "Other numbers", "allow_unlisted": "Outside the allow-list",
}

# Which model a reference or a path id points to, by the words around it.
REFS = [
    (("customer",), "customers.Customer"), (("item", "items", "dish"), "catalog.Item"),
    (("stock_item", "stock"), "inventory.StockItem"), (("supplier",), "inventory.Supplier"),
    (("location", "outlet"), "tenancy.Location"), (("member", "membership", "staff", "assignee_member", "served_by",
                                                    "person", "members"), "tenancy.Membership"),
    (("resource", "resources", "table", "to", "target"), "resources.Resource"), (("floor", "floors"), "resources.Floor"),
    (("role", "role_id", "roles"), "access.Role"), (("order", "orders", "bill"), "sales.Order"),
    (("offer", "offers"), "marketing.Offer"), (("leave",), "people.LeaveRequest"), (("leave_type",), "people.LeaveType"),
    (("task", "tasks"), "tasks.Task"), (("expense", "expenses"), "money.Expense"),
    (("category",), "catalog.Category"), (("category",), "money.ExpenseCategory"),
    (("recurring",), "money.RecurringExpense"), (("purchase", "purchases"), "inventory.Purchase"),
    (("po", "orders"), "inventory.PurchaseOrder"), (("campaign", "campaigns"), "marketing.Campaign"),
    (("shift", "shifts"), "people.Shift"), (("ticket", "tickets"), "sales.KitchenTicket"),
    (("refund", "refunds"), "sales.Refund"), (("count", "counts"), "inventory.StockCount"),
    (("checklist", "checklists"), "tasks.Checklist"), (("camera", "cameras"), "cctv.Camera"),
    (("influencer", "influencers"), "marketing.Influencer"), (("post", "posts"), "marketing.Post"),
    (("ad", "items"), "ads.Ad"), (("feedback",), "feedback.Feedback"),
    (("template", "message-templates"), "messaging.MessageTemplate"), (("messages",), "messaging.CustomerMessage"),
]


def _label_of(obj) -> str:
    cls = type(obj).__name__
    if cls == "Membership":
        user = getattr(obj, "user", None)
        return (getattr(user, "name", "") or getattr(obj, "title", "") or getattr(user, "phone", "") or "").strip()
    if cls == "LeaveRequest":
        who = _label_of(obj.membership) if getattr(obj, "membership_id", None) else ""
        start, end = getattr(obj, "start", None) or getattr(obj, "start_date", None), getattr(obj, "end", None) or \
            getattr(obj, "end_date", None)
        return f"{who} {start or ''}{f' to {end}' if end and end != start else ''}".strip()
    if cls == "Expense":
        return f"{obj.vendor or obj.note or 'Expense'} ₹{obj.amount_paise / 100:,.0f} on {obj.spent_on}"
    if cls == "Order":  # a held bill has no number yet: say whose it is and how much
        who = obj.customer_name or (obj.resource.name if obj.resource_id else "") or obj.bill_number or "Bill"
        return f"{who} ₹{obj.total_paise / 100:,.0f}{f' ({obj.bill_number})' if obj.bill_number and who != obj.bill_number else ''}"
    for attr in ("name", "title", "bill_number", "number", "code", "invoice_number"):
        value = getattr(obj, attr, None)
        if value not in (None, ""):
            return str(value)
    return str(obj)[:60]


def _lookup(value: str, hints: tuple) -> str:
    from django.apps import apps

    try:
        uuid.UUID(str(value))
    except ValueError:
        return ""
    ordered = [m for words, m in REFS if set(hints) & set(words)] + [m for _, m in REFS]
    for label in dict.fromkeys(ordered):
        try:
            model = apps.get_model(label)
        except LookupError:
            continue
        manager = getattr(model, "objects", None)
        obj = manager.filter(id=value).first() if manager is not None else None
        if obj is not None:
            return _label_of(obj)
    return ""


def _rupees(paise) -> str:
    try:
        return f"₹{int(paise) / 100:,.2f}".replace(".00", "")
    except (TypeError, ValueError):
        return str(paise)


def _show(f: Field | None, key: str, value) -> str:
    if value is None:
        return "none"
    if key.endswith("_paise"):
        return _rupees(value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        parts = []
        for v in value[:6]:
            if isinstance(v, dict):
                name = next((_lookup(str(v[k]), (k,)) or str(v[k]) for k in ("item", "stock_item", "name", "member", "phone")
                             if v.get(k)), "")
                qty = v.get("qty")
                amount = next((_rupees(v[k]) for k in v if k.endswith("_paise") and v[k] is not None), "")
                parts.append(" ".join(x for x in (f"{qty} ×" if qty not in (None, "") else "", name, amount) if x)
                             or f"{len(v)} values")
            else:
                parts.append(_lookup(str(v), (key,)) or str(v))
        return ", ".join(parts) + (f" and {len(value) - 6} more" if len(value) > 6 else "")
    if isinstance(value, dict):
        return ", ".join(f"{k.replace('_', ' ')} {_show(None, k, v)}" for k, v in list(value.items())[:4])
    text = str(value)
    if (f is not None and f.type == "uuid") or re.fullmatch(r"[0-9a-f-]{36}", text):
        return _lookup(text, (key, key.replace("_id", ""))) or "(not found)"
    if f is not None and f.enum:
        return text.replace("_", " ")
    return text if len(text) <= 120 else text[:117] + "…"


def _rows(op: Op, path_params: dict, body: dict) -> list[dict]:
    rows = []
    segs = _segments(op.path)
    for p in op.params:
        value = str(path_params.get(p) or "")
        before = op.path.split("{" + p + "}")[0].strip("/").split("/")
        noun = before[-1] if before else p
        name = _lookup(value, (noun, p.replace("_id", ""), *segs))
        rows.append({"key": p, "label": _singular(noun).replace("-", " ").capitalize(), "value": name or value[:8]})
    by_name = {f.name: f for f in op.fields}
    for key, value in body.items():
        f = by_name.get(key)
        label = LABELS.get(key) or key.replace("_paise", "").replace("_id", "").replace("_", " ").capitalize()
        rows.append({"key": key, "label": label, "value": _show(f, key, value)})
    return rows[:12]


def _recipients(op: Op, body: dict, given: str) -> str:
    if given.strip():
        return given.strip()[:120]
    for k in ("phone", "email", "customer_phone", "customer_email", "to"):
        if body.get(k):
            return str(body[k])
    return ""


def _owner_guard(op: Op, path_params: dict, body: dict) -> str:
    """Nothing by voice may change who owns the business."""
    if not op.id.startswith("members_"):
        return ""
    from access.models import Role
    from tenancy.models import Membership

    role_id = body.get("role_id")
    if role_id and Role.objects.filter(id=role_id, key="owner").exists():
        return "Owners are added or changed only in Settings, not by voice."
    target = path_params.get("id")
    if target and Membership.objects.filter(id=target, role__key="owner").exists():
        return "Owners are changed only in Settings, not by voice."
    return ""


def _fill_outlet(op: Op, given: dict, membership, here: str = "") -> dict:
    """A required outlet the person didn't name: the one Focus is working in (`here`), else theirs when they work at
    only one."""
    need = next((f for f in op.fields if f.name == "location" and f.required), None)
    if need is None or given.get("location"):
        return given
    from tenancy.models import Location

    outlets = Location.objects.filter(is_active=True)
    if not membership.all_locations:
        outlets = outlets.filter(id__in=membership.location_ids())
    if here and outlets.filter(id=here).exists():
        return {**given, "location": here}
    ids = list(outlets.values_list("id", flat=True)[:2])
    return {**given, "location": str(ids[0])} if len(ids) == 1 else given


def _offer_summary(body: dict) -> str:
    """'Offer code COLD10: 10% off the whole bill, any day, till 30 Nov': exactly what the saved offer does."""
    value = body.get("value")
    off = f"₹{value} off" if body.get("kind") == "flat" else f"{value}% off"
    bits = [f"Offer code {body.get('code', '')}: {off} the whole bill, any day"]
    if body.get("min_bill_paise"):
        bits.append(f"on bills of ₹{int(body['min_bill_paise']) // 100} or more")
    if body.get("max_discount_paise"):
        bits.append(f"up to ₹{int(body['max_discount_paise']) // 100} off")
    if body.get("valid_from"):
        bits.append(f"from {body['valid_from']}")
    if body.get("valid_until"):
        bits.append(f"till {body['valid_until']}")
    if body.get("max_uses"):
        bits.append(f"{body['max_uses']} uses")
    return ", ".join(bits)[:200]


def _ticket_summary(path: str) -> str:
    """'Move KOT 12 (Table 3) from new to preparing': one step on (new → preparing → ready → served), said as it is."""
    from sales.models import KitchenTicket

    found = re.match(r"^/api/kitchen/tickets/([0-9a-fA-F-]{36})/advance/$", path or "")
    ticket = (KitchenTicket.objects.select_related("order__resource").filter(id=found.group(1)).first()
              if found else None)
    if ticket is None:
        return ""
    flow = ["new", "preparing", "ready", "served"]
    if ticket.status not in flow:
        return ""
    to = flow[min(flow.index(ticket.status) + 1, len(flow) - 1)]
    where = ticket.order.resource.name if ticket.order.resource_id else (
        f"token {ticket.order.token}" if ticket.order.token else "")
    return f"Move KOT {ticket.number}{f' ({where})' if where else ''} from {ticket.status} to {to}"


def _phone(raw) -> str:
    """A phone number as said ("98765 43210", "+91-98…") → +91XXXXXXXXXX for Indian mobiles; else as given."""
    text = str(raw or "").strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return f"+91{digits}" if len(digits) == 10 and digits[0] in "6789" else text


def _defaults(op: Op, given: dict) -> dict:
    """Sensible values for what people leave out: today for a required date, a normal bill for an expense (not petty
    cash) unless they said so, and phone numbers written the way the app keeps them."""
    out = dict(given)
    today = timezone.localdate().isoformat()
    for f in op.fields:
        if f.type == "date" and f.required and not out.get(f.name):
            out[f.name] = today
        if f.name in ("phone", "customer_phone", "mobile") and out.get(f.name):
            out[f.name] = _phone(out[f.name])
    if op.id == "money_expenses_create" and not out.get("kind") and any(f.name == "kind" for f in op.fields):
        out["kind"] = "bill"
    return out


def prepare(args: dict, membership, created: list) -> dict:
    from . import bills
    from .models import PendingAction

    args = bills.reroute_send(args)  # a bill sent the old way goes the tracked way (its message log and status)
    op = registry().get(str(args.get("operation_id") or ""))
    if op is None:
        return {"error": "No such operation. Call find_operations first."}
    if op.method == "GET":
        return {"error": f"{op.id} only reads: use read for it (no confirmation needed)."}
    if not _allowed(op, _perms(membership)):
        return {"error": f"Your role can't do this: {op.title}."}

    path_params = {k: str(v) for k, v in (args.get("path_params") or {}).items() if v not in (None, "")}
    given = args.get("body") or {}
    if not isinstance(given, dict):
        return {"error": "body must be an object of inputs by name."}
    given = dict(given)
    for p in op.params:  # the record's id said in the body: it names the record, it isn't an input
        if p in given and not any(f.name == p for f in op.fields):
            said = given.pop(p)
            if said not in (None, ""):
                path_params.setdefault(p, str(said))
    # "Make it ₹12,000" on the current bill: its id is filled in (Focus sends the bill card in front as _focus_bill).
    path_params = bills.resolve(op, path_params, membership, str(args.get("_focus_bill") or ""))
    path, problem = _fill_path(op, path_params)
    if problem:
        return {"error": problem}
    errors, ignored = [], []
    # The outlet Focus is working in, when the screen sent it (hidden from the model's own inputs).
    here = str(args.get("_focus_outlet") or "")
    if str(given.get("location") or "").strip().lower() in THIS_OUTLET:
        given["location"] = _this_outlet(membership, here)[0] or None
        if given["location"] is None:
            given.pop("location")
    given = _fill_outlet(op, given, membership, here)
    given = bills.default_outlet(op, given, membership)  # a bill with no outlet named: the first, as create_bill does
    given = bills.fill_order(op, given, membership, str(args.get("_focus_bill") or ""))
    if op.method == "POST":
        given = _defaults(op, given)
    body = _object(op.fields, given, errors, partial=op.method == "PATCH", ignored=ignored)
    if ignored:
        return _refuse_inputs(op, ignored)
    if errors:
        return {"error": "Fix these first: " + "; ".join(errors[:6]) + ".",
                "note": "Ask for everything missing that is required, together, in one short question (optional inputs get defaults)."}
    if op.method == "PATCH" and not body and op.fields:
        return {"error": "Nothing to change: say what to change."}
    guard = _owner_guard(op, path_params, body) or bills.pay_guard(op, body) or bills.void_guard(op, path)
    if not guard and body.get("allow_unlisted"):
        from messaging.outbox import may_override

        guard = "" if may_override(membership) else "Only the owner can send outside the allow-list."
    if guard:
        return {"error": guard}
    recipients = _recipients(op, body, str(args.get("recipients") or "")) if op.sends else ""
    # Paying a bill sends it to the customer on the bill (if they gave a number), as checkout does: nobody to name.
    if op.sends and op.id not in ("orders_create", "orders_pay_create") and not recipients:
        return {"error": "This sends a message. Say who will get it (recipients), then prepare it again."}
    summary = " ".join(str(args.get("summary") or "").split())[:200] or op.title
    if op.id == "marketing_offers_create":
        # Say only what the saved offer does (it applies to the whole bill, any day), never a scope it can't keep.
        summary = _offer_summary(body)
    if op.id == "kitchen_tickets_advance_create":
        summary = _ticket_summary(path) or summary  # what one step on really does, never "ready" for "preparing"
    if body.get("allow_unlisted") and "allow-list" not in summary:
        summary = f"{summary[:170]} (outside the allow-list)"  # the card says so before the yes
    params = {"operation_id": op.id, "method": op.method, "path": path, "body": body, "title": op.title,
              "module": op.module, "rows": _rows(op, path_params, body), "sends_messages": op.sends,
              "money": op.money, "recipients": recipients}
    action = PendingAction.objects.create(kind=PendingAction.Kind.API_OPERATION, summary=summary, params=params,
                                          requested_by=membership)
    created.append({"action_id": str(action.id), "summary": summary})
    out = {"status": "waiting_for_confirmation", "action_id": str(action.id), "summary": summary,
           "will_do": op.title, "note": "It has not happened yet. Ask 'Shall I?' and wait for a clear yes."}
    if op.sends:
        out["sends_messages"] = op.sends
        out["recipients"] = recipients or "the customer on the bill, if they gave a phone or email"
        out["note"] += " Say who will get the message before asking."
    if op.money:
        out["money"] = True
    return out


def _refuse_inputs(op: Op, ignored: list) -> dict:
    """'This can't be set here: membership': an input the API won't take is never dropped quietly, so Vidhura can't
    confirm something that didn't happen (leave filed for the wrong person)."""
    fixed = [k for k in ignored if k in op.read_only]
    unknown = [k for k in ignored if k not in op.read_only]
    said = []
    if fixed:
        said.append(f"This can't be set here: {', '.join(fixed)} (the app fills it in itself).")
    if unknown:
        said.append(f"{op.id} has no input {', '.join(unknown)}.")
    inputs = ", ".join(_money_name(f.name) for f in op.fields[:24]) or "none"
    return {"error": (" ".join(said) + f" Its inputs: {inputs}.")[:600],
            "note": "Nothing was prepared. Prepare it again with only these inputs; if what the person asked needs "
                    "one that isn't there, tell them plainly it can't be done this way. Never say it is done."}


# ---- doing it ------------------------------------------------------------------------------------------------------

def _facts(out) -> str:
    if not isinstance(out, dict):
        return ""
    inner = out.get("order") if isinstance(out.get("order"), dict) else out
    bits = []
    for key in ("bill_number", "number", "name", "title", "code", "status"):
        v = inner.get(key)
        if isinstance(v, str | int) and str(v).strip() and len(bits) < 2:
            bits.append(f"{key.replace('_', ' ')} {v}")
    return ", ".join(bits)


def confirm(action, membership):
    """Run the prepared operation now, as the person confirming: the view checks their permission itself."""
    from audit.services import record

    from .models import PendingAction

    p = action.params or {}
    op = registry().get(p.get("operation_id", ""))
    pattern = "^" + re.sub(r"\\\{[^}]+\\\}", r"[^/]+", re.escape(op.path)) + "$" if op else ""
    if op is None or op.method != p.get("method") or not re.match(pattern, p.get("path", "")):
        raise OperationFailed("That can't be done any more.")
    status, out = _call(membership, op.method, p["path"], body=p.get("body") or {}, key=f"ai-{action.id}")
    action.decided_at = timezone.now()
    if status >= 400:
        action.status, action.result = PendingAction.Status.FAILED, _words(out, status)[:300]
        action.save()
        raise OperationFailed(action.result)
    if isinstance(out, dict) and out.get("sent") is False and out.get("error"):
        # The app answered, but the message didn't go (held back, or refused by WhatsApp or the mail server): it is
        # kept in the customer's history as it is, and never reported as done.
        why = out.get("status_note") if out.get("can_override") else out["error"]  # "Say 'send anyway'…"
        action.status, action.result = PendingAction.Status.FAILED, f"Not sent: {why}"[:300]
        p["response"] = _trim(out)
        action.params = p
        action.save()
        raise OperationFailed(action.result)
    facts = _facts(out)
    action.status = PendingAction.Status.DONE
    action.result = f"Done: {action.summary}" + (f" ({facts})" if facts else "")
    action.result = action.result[:300]
    p["response"] = _trim(out) if isinstance(out, dict) else {}
    if isinstance(out, dict) and out.get("status_note"):
        p["status_note"] = str(out["status_note"])[:400]  # said word for word: never cut short
    action.params = p
    action.save()
    record("ai.action_confirmed", entity=action, summary=f"Confirmed AI action: {action.summary}")
    return action


# ---- tools ---------------------------------------------------------------------------------------------------------

TOOLS = [
    {"name": "find_operations",
     "description": "Find how to do anything in the app that no other tool covers: staff, leave, shifts, attendance, "
                    "pay, suppliers and purchases, purchase orders, stock items and counts, wastage, expenses and "
                    "regular bills, udhaar collection, customers, loyalty points, offers and campaigns, menu items, "
                    "prices and categories, tables, the kitchen queue (KOT: what is pending, preparing or ready), "
                    "refunds and voids, outlets and settings. "
                    "Give what the person wants in a few words; it returns the best matching operations and their "
                    "inputs. Then use read to find ids by name, and prepare_operation to do it.",
     "input_schema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "e.g. 'approve leave', 'collect udhaar', 'change menu price'"}},
         "required": ["query"]}},
    {"name": "read",
     "description": "Read from the app with a read operation from find_operations: to look something up, or to find "
                    "the id of a customer, staff member, menu item, stock item, supplier, table, bill, leave request "
                    "and so on by name. Needs no confirmation. Returns the first few rows, trimmed; use match to "
                    "narrow them.",
     "input_schema": {"type": "object", "properties": {
         "operation_id": {"type": "string"},
         "path_params": {"type": "object", "description": "e.g. {\"id\": \"<id from another read>\"}"},
         "query": {"type": "object", "description": "The operation's query inputs, e.g. {\"q\": \"Ravi\"}"},
         "match": {"type": "string", "description": "Words to look for in the rows, e.g. a name or a bill number"}},
         "required": ["operation_id"]}},
    {"name": "prepare_operation",
     "description": "Prepare a change with an operation from find_operations. It does NOT happen yet: it waits for "
                    "the person's yes (then call confirm_action with the action_id). Use ids from read, never "
                    "guessed. Money is in rupees: use the _rupees input names. Leave out inputs you don't know.",
     "input_schema": {"type": "object", "properties": {
         "operation_id": {"type": "string"},
         "path_params": {"type": "object", "description": "e.g. {\"id\": \"<id from read>\"}"},
         "body": {"type": "object", "description": "The inputs, by name"},
         "summary": {"type": "string", "description": "What will happen, in one short plain sentence, naming who "
                                                      "or what, e.g. \"Approve Ravi's leave for 24-25 Nov\""},
         "recipients": {"type": "string", "description": "Who will get a message, when the operation sends one"}},
         "required": ["operation_id", "summary"]}},
]
NAMES = {t["name"] for t in TOOLS}

PROMPT = (
    "\n\nEverything else in the app can be done by voice too (staff, leave, shifts, attendance, pay, suppliers, "
    "purchases, stock, wastage, expenses, regular bills, udhaar, customers, loyalty, offers, campaigns, menu and "
    "prices, tables, kitchen tickets, refunds, settings). Use a dedicated tool when one fits. Otherwise: call "
    "find_operations with what they want in a few words; if it needs an id, call read on a list operation with "
    "match set to the name (never guess an id); then call prepare_operation with the operation_id, path_params, "
    "body and a short summary, and ask 'Shall I?'. For one or two things the person dictates (a customer, an "
    "expense, a supplier, a menu item, an offer, a shift), prefer prepare_operation so their spoken yes saves it; "
    "keep prepare_records for many records at once. If a required input is missing, ask one short question for it; "
    "never ask about optional inputs (leave them out, the app fills its defaults). "
    "Money is in rupees. Never say it is done until confirm_action succeeds; if it fails, say why in plain words "
    "and offer to fix it. When an operation sends a message (sends_messages), always say who will get it and how "
    "(WhatsApp, SMS or email) before asking. When it moves money, say the amount.")


def run(name: str, args: dict, *, membership, created: list) -> dict:
    args = args or {}
    if name == "find_operations":
        return find_operations(str(args.get("query") or ""), membership)
    if name == "read":
        return read(args, membership, created)
    if name == "prepare_operation":
        return prepare(args, membership, created)
    return {"error": f"Unknown tool {name}"}
