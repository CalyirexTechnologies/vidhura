"""Two-way voice for Focus mode (OpenAI Realtime over WebRTC).

The browser talks to OpenAI directly with a short-lived key minted here. The session already carries Vidhura's
instructions and every Vidhura tool; when the voice model calls a tool, the browser asks this server to run it (with
the person's own permissions and the same confirm-first actions) and passes the result back. Usage is reported back
here and metered like every other paid call.
"""

import json
import logging
import re
import urllib.error
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from metering import credits
from metering.services import record_cost

from . import action_tools, agent, bills, operations, suggestions, tools, workflow

log = logging.getLogger("ai.realtime")


class RealtimeUnavailable(Exception):
    pass


CONFIRM_TOOLS = [
    {"name": "confirm_action", "description": "Carry out a pending action ONLY right after the person clearly said yes "
     "to that exact action (yes, haan, ok, go ahead).", "input_schema": {"type": "object", "properties": {
         "action_id": {"type": "string"}}, "required": ["action_id"]}},
    {"name": "cancel_action", "description": "Drop a pending action when the person says no or cancel.",
     "input_schema": {"type": "object", "properties": {"action_id": {"type": "string"}}, "required": ["action_id"]}},
    # Answered by the Focus screen itself (the drafts card's Save and Throw away), never by this server.
    {"name": "answer_drafts", "description": "When drafts from prepare_records are on the screen and the person "
     "answers 'Shall I save them?': answer yes saves them all, no throws them away. The screen does it and returns "
     "what happened.", "input_schema": {"type": "object", "properties": {
         "answer": {"type": "string", "enum": ["yes", "no"]}}, "required": ["answer"]}},
    # Billing by voice: a UPI QR on the bill card; the screen watches for the payment and closes the bill itself.
    {"name": "collect_upi", "description": "Show a UPI QR for an open bill's exact total (the current bill when none "
     "is named, else by its table or bill number) so the customer can scan and pay: also for 'proceed with payment' "
     "and 'show the QR again' (a QR still valid comes back as it is). It moves no money, so never ask first. The "
     "screen watches for the payment, closes the bill as paid by UPI and tells you.", "input_schema": {
         "type": "object", "properties": {"table": {"type": "string"}, "bill": {"type": "string"}}}},
    {"name": "mark_upi_paid_test", "description": "Only for a TEST (sandbox) UPI QR on the screen, when the person "
     "says the customer has paid: marks the test payment paid. A real QR confirms itself.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "cancel_upi_qr", "description": "Cancel the UPI QR on the screen, when the person says cancel or that "
     "the customer will pay another way.", "input_schema": {"type": "object", "properties": {}}},
    # Opening a screen ends Focus, so the screen asks first; its yes is a confirm_action with the id it returns.
    {"name": "open_screen", "description": "Leave Focus and open a screen of the app, ONLY when the person says to "
     "open or go to a screen or page ('open the profit screen', 'go to the stock page'): profit, sales report, sell, "
     "menu, stock, orders, tables, kitchen, customers, marketing, loyalty, attendance, to-do, expenses, credits, "
     "audit log, cameras, settings, Ask Vidhura. Not for 'show me sales again' or 'go back to sales': that means the "
     "card here, so call that card's tool again. It returns an action_id and waits for a yes: ask 'Shall I open the "
     "… screen?', then confirm_action on a clear yes.", "input_schema": {"type": "object", "properties": {
         "screen": {"type": "string", "description": "The screen in the person's words, e.g. 'profit'"}},
         "required": ["screen"]}},
    # Moving between cards on the Focus screen itself.
    {"name": "go_back", "description": "Show the previous card again, when the person says 'go back', 'previous "
     "screen', 'back' or 'show the last one again'. Nothing changes and nothing closes; the screen does it.",
     "input_schema": {"type": "object", "properties": {}}},
    # The camera on the Focus screen: a bill, receipt or invoice photo read into drafts (the same as adding by photo).
    {"name": "camera", "description": "The camera on the Focus screen, for a photo of a bill, receipt, invoice or "
     "price list to read into drafts (the same as adding by photo): 'scan this bill', 'take a photo of this invoice'. "
     "action open shows the camera; take takes the photo now ('take it', 'click'); close puts it away. The screen "
     "reads the photo, puts the drafts up and tells you; then ask 'Shall I save them?' and answer with answer_drafts.",
     "input_schema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["open", "take", "close"]}}, "required": ["action"]}},
]
REPORTS_PROMPT = (
    "\n\nToday's report and email campaigns. 'How were today's sales?', 'how did today go?', 'the end of day report', "
    "'today's report' or 'the day-end summary': read "
    "home_eod_report_retrieve (a card) and say its headline and the change on yesterday in a sentence or two, then "
    "offer 'Want the detailed report by email?'. On yes: read home_digest_settings_retrieve; if email is empty, ask "
    "for the address, repeat it back, and after a yes set it with home_digest_settings_update (a PUT: send the "
    "current is_active and times too). Then prepare_operation home_eod_report_email_create with body {} and "
    "recipients = that email, say who gets it, and confirm_action on a clear yes. Say its status_note as it is: sent "
    "means only accepted by the mail server (never 'delivered'); held means email isn't set up, so it was saved as a "
    "preview and not sent; failed: the reason and when it is tried again. 'Did it go?' is read "
    "home_eod_report_deliveries_list. "
    "An email campaign ('an email campaign offering 15% off cappuccino'): prepare_operation "
    "marketing_email_campaigns_draft_create with objective (item from catalog_items_list, audience and days only if "
    "said): it drafts at once, saving and sending nothing. If its audience isn't confident, ask 'Who should get it: "
    "your existing customers, people who haven't come in for 90 days, or everyone on your email list?' "
    "(existing_customers; lapsed_days with days; subscribers) and draft again. Always say how many can get it "
    "(eligible) and who is left out (no email, no consent, unsubscribed), and read out any warnings: with few emails "
    "on file it may reach one person, so say so plainly. Save it with marketing_campaigns_create {name, channel "
    "email, audience, days, item, subject, message, objective} after a yes, then read "
    "marketing_campaigns_preview_retrieve (a card). Changes: marketing_campaigns_partial_update, then the preview "
    "again. 'Approve and send': prepare_operation marketing_campaigns_send_create with body send_with from the preview "
    "and recipients 'N customers who said yes'; on a clear yes confirm_action, then read marketing_campaigns_retrieve "
    "and say its email_stats as they are (accepted, held, failed, queued), never opens or delivered. Email isn't set "
    "up here, so every email is held: say so honestly. A 409 means the email changed since the preview: show the "
    "preview again. 'Stop sending' is marketing_campaigns_cancel_create. "
    "A WhatsApp campaign, or a campaign with no channel named ('start a marketing campaign on WhatsApp for "
    "tiramisu, limited time for afternoon cravings', 'send an offer to my regulars'): never stop at ideas and never "
    "ask who should get it. Use the item's real name and price (call menu if you don't have them), write the message "
    "yourself in two or three short lines (the item, its real price, the offer or time limit they said, {name} for "
    "the customer's first name; nothing that isn't true) and prepare_operation marketing_campaigns_create at once "
    "with {name, channel whatsapp, audience, message, offer only when they named an offer code (its id from "
    "marketing_offers_list)}. The audience is all (everyone who said yes to offers) unless they named a group: "
    "regular, occasional, new, slipping, lapsed, birthday, big_spenders or loyalty. The draft card goes up on the "
    "screen with who it can reach: say how many customers can get it and that customers who haven't said yes to "
    "offers are left out, then 'Shall I save the draft?'. Saving sends nothing. After the yes the campaign card "
    "shows (there is no preview for WhatsApp: read marketing_campaigns_retrieve to show it again). Changes before "
    "sending: marketing_campaigns_partial_update. Send only after a clear 'send it': prepare_operation "
    "marketing_campaigns_send_create with recipients 'N customers who said yes to offers, on WhatsApp', then "
    "confirm_action on that yes. Marketing has a monthly budget: the draft says what this campaign costs and what "
    "would be left; if a send comes back over_budget, say its line, and if can_override is true ask 'Send it "
    "anyway?'; on a clear yes prepare marketing_campaigns_send_create again with over_budget_ok true. Anyone else "
    "is told only the owner can. When a saved expense comes back with a budget_warning, say it in one sentence. "
    "'How much of my marketing budget is left?' is expenses_overview's budgets; 'set the marketing budget to ₹5,000' "
    "is money_budgets_update {main marketing, amount_paise}. 'Cancel the campaign' is marketing_campaigns_cancel_create. 'Show my campaigns' or "
    "'how did my last campaign do?': read marketing_campaigns_list (a card) and say the latest one's status, how many "
    "it went to, how many came back and their sales. A campaign to two or three named people: a campaign goes to an "
    "audience, not to chosen people, so say so and offer to send the message to each saved customer instead "
    "(customers_message_preview_retrieve, then a yes for each), only to customers who said yes to offers.")
# Operations that only draft words (nothing saved, nothing sent): done at once, with no yes to ask for.
DRAFT_NOW = {"marketing_email_campaigns_draft_create"}

# Answered on the Focus screen. (mark_upi_paid_test and cancel_upi_qr are answered there too, and here when no screen
# did, e.g. a typed conversation.)
SCREEN_TOOLS = {"answer_drafts", "open_screen", "go_back", "camera"}
# Tools whose results Focus shows as a card (the chat's figures, plus sales by day and AI credits).
FOCUS_VISUALS = {*agent.VISUAL_TOOLS, "sales_trend", "ai_credits"}


def tool_specs() -> list[dict]:
    specs = []
    # The chat's open_screen (opens at once) and fill_bill (the Sell screen) are left out: Focus asks before it opens
    # a screen (its own open_screen above) and makes real bills.
    chat_only = ("open_screen", "fill_bill")
    for t in [*tools.TOOLS, *[a for a in action_tools.TOOLS if a["name"] not in chat_only], *CONFIRM_TOOLS,
              *workflow.TOOLS, *suggestions.TOOLS]:  # guided jobs, and what to bring up unasked
        specs.append({"type": "function", "name": t["name"], "description": t["description"][:1000],
                      "parameters": t.get("input_schema") or {"type": "object", "properties": {}}})
    return specs


def instructions(tenant, language: str) -> str:
    return agent.system_prompt(tenant, language) + (
        "\n\nYou are Vidhura in Focus mode: a voice conversation, like a trusted manager standing next to the owner. "
        "Speak naturally and briefly: one to three short sentences, the most important thing first, numbers the way "
        "people say them. Language: every word you say, including the short line before a tool call ('let me "
        "check…') and every 'Shall I?', is in the language and script the person just used: Telugu in Telugu, "
        "Kannada in Kannada, Hindi in Hindi, and Hinglish (Hindi in English letters, mixed with English) stays "
        "Hinglish in English letters, never Devanagari (a Hinglish 'Table 1 ka bill banao' gets a Hinglish 'Theek "
        "hai, Table 1 ka bill ready hai. Kar doon?'). Ask for a yes in the person's language: in English it is "
        "'Shall I?'; in Hindi 'कर दूँ?' (Hinglish 'Kar doon?'); in Kannada 'ಮಾಡಲೇ?'; in Telugu 'చేయనా?'. A Hindi, "
        "Kannada or Telugu reply never ends with an English 'Shall I?', even when a tool's note quotes one. Only English, Hindi, Kannada or Telugu, never "
        "Urdu or any other language. If they switch, you switch. Never read out long lists or data tables: the "
        "screen shows cards for what your tools return, so summarise and say 'it's on the screen' (naming two or "
        "three things, such as the tables waiting to be cleaned, is fine). Answer every part of the question. "
        "To do something (start a bill, take payment, send a bill, mark sold out, order stock, add a task), call the "
        "action tool: it waits for a yes. Then ask 'Shall I?' in one short sentence. When they clearly say yes, call "
        "confirm_action with that action's id; if they say no or cancel, call cancel_action. If they change it "
        "('make it three coffees'), cancel the old one and make a new one. "
        "A shop is noisy: you will hear staff and customers talking to each other. Act only on what is said to you. "
        "If what you heard is people chatting, half a sentence, someone else's name being called, or doesn't ask "
        "you anything, don't answer it and call no tools: stay silent and wait. A yes or no counts only right after "
        "you asked about that action; a 'yes' out of nowhere confirms nothing. If you aren't sure it was meant for "
        "you, ask once, briefly ('Was that for me?'). "
        "To record one to three things they tell you (an expense paid, a customer, a supplier, a menu item, stock "
        "bought, a staff member), use find_operations, then read for any id, then prepare_operation, and ask 'Shall "
        "I?': their spoken yes saves it with confirm_action. This replaces the prepare_records rule above. Use "
        "prepare_records only for many records at once, or for photos and files; then say the drafts are on the "
        "screen and ask 'Shall I save them?'. When they answer, call answer_drafts with yes or no (never "
        "confirm_action for drafts); the screen saves or throws them away and returns what happened. If you are told "
        "the screen already handled their answer, just say what happened. "
        "Billing by voice: bills are made and paid here in Focus, never on the Sell screen. 'Create a bill for table "
        "4, two cappuccinos' or 'bill a women's haircut' is create_bill with the menu's item names (a chair or room "
        "works like a table; a walk-in needs none), then 'Shall I?'. When they approve it, confirm_action saves the "
        "open bill; then ask how they'd like to receive it, naming only the methods the result lists. For UPI call "
        "collect_upi (a QR moves no money, so never ask before showing it): say the total and that the customer can "
        "scan to pay. The screen watches for the payment, closes the bill as paid by UPI and tells you; then say it "
        "was received and offer to send the bill. Cash or card: take_payment, then 'Have you received it?'. If the QR "
        "can't be made, say so and offer cash or card. If the person says the customer paid while a test QR is "
        "showing, call mark_upi_paid_test; if they say cancel, call cancel_upi_qr. "
        "If a tool returns an error, say in one short sentence that it didn't work and offer to try again; never go "
        "quiet. "
        "To open a screen of the app, call open_screen and ask to confirm; never say you can't open screens. "
        "'Go back to sales', 'show me the stock again' means that card here: call its tool again; only 'open' or "
        "'go to' a screen or page is open_screen. 'Go back', 'previous screen' or 'back' alone is go_back (the "
        "previous card comes back). 'Cancel that' or 'leave it' while something waits for a yes is cancel_action for "
        "it. 'Scan this bill' (or a receipt or invoice) is camera with action open: say 'Hold it up to the camera and "
        "say take it' in one short sentence; when they say take it, call camera with action take. If the camera is "
        "blocked, say so plainly and that they can choose a photo with the button on the screen. If something is "
        "refused because of the person's role, say so plainly and don't offer to open that screen. "
        "'Plan a WhatsApp offer for Tiramisu this afternoon', 'start a campaign', 'send an offer to my customers' is a "
        "WhatsApp campaign, not ideas: prepare_operation marketing_campaigns_create in this same reply (audience all "
        "unless they named a group: never ask who gets it), so its draft card is on the screen (the WhatsApp campaign "
        "rule below). 'Write an Instagram post for our masala dosa' (or Facebook): write the caption from the menu's "
        "real item and price and prepare_operation marketing_posts_create {platform instagram, caption, hashtags, "
        "status draft} in the same reply, then 'Shall I save it as a draft post?'. "
        "Campaign, Instagram or social post ideas ('suggest some Instagram campaigns', 'any campaign ideas?'): call menu "
        "first and suggest two "
        "or three ideas built on its real items or services and prices (a combo, an offer on a popular service, a "
        "before-and-after post), each in one line. To start, plan, create or send a campaign is not a request for "
        "ideas: draft it on the screen at once (the WhatsApp campaign rule below). For ideas, offer to draft one: on "
        "yes, find_operations 'AI-written drafts "
        "for a campaign or post' (marketing_write_create) or 'Add a social media post' (marketing_posts_create) and "
        "prepare_operation it, then 'Shall I?'. Don't answer with find_opportunities or apply_proposal for this unless "
        "they ask for those. "
        "Camera, hygiene or dress-code alerts: camera_checks (include_test only when the person says 'including "
        "test or demo feeds'), or read cctv_alerts_list (it leaves test feeds out by default); acknowledge one with "
        "cctv_alerts_acknowledge_create or mark it a false alarm with cctv_alerts_false_alarm_create, after a yes. "
        "To-do: a task for a team member ('a task for Meena: clean the coffee machine by 4 pm') is add_task with "
        "assignee and due_time; a reminder for another day ('remind me to renew the FSSAI licence next week') is "
        "add_task with due_date (that day, e.g. a week from today) and a short title. 'Mark it done' for a task: read "
        "tasks_list (match its title) and prepare_operation tasks_progress_create with all_done true, then 'Shall I?'. "
        "Service timings, how fast tables turn, time to order, or how long table visits take (seen by the CCTV "
        "camera): read vision_timings_retrieve, and vision_visits_list for each visit; floor_and_checklists only "
        "shows who sits where now, never the timings. "
        "A question your named tools don't cover (licence expiry, whether WhatsApp is linked, kitchen tickets now, "
        "suppliers, leave, anything in the app): call find_operations for a read and read it before ever saying you "
        "can't see it. The CA pack is a file: offer to open the Reports screen (open_screen). Past conversations: offer "
        "to open History. A bill they'll pay later stays open: no QR unless they choose UPI. The camera here reads "
        "bills, receipts and invoices into drafts; a proof photo for a checklist step is added on the To-do screen "
        "(offer to open it). "
        "'What's selling best' names menu items by how many sold (skip 'Custom amount': that is an amount bill, not an "
        "item). "
        "Dates: 'this weekend' said on a Saturday or Sunday means today to Sunday; on a weekday, the coming Saturday and "
        "Sunday; 'next week' is seven days from today. "
        "Ask as little as possible: use sensible defaults for anything optional (today's date, this outlet, phone "
        "numbers as said; an expense is kind 'bill' even when paid in cash, 'petty' only when they say petty cash or "
        "from the drawer) and ask at most one short question, only for what is truly required and missing. When "
        "they answer it, go straight on and prepare it in the same reply; never stop at 'got it'. Never claim a condition the app can't keep: an offer applies to the whole bill "
        "for everyone (it can't be limited to one item or to weekdays yet), so if they ask for that, say so plainly "
        "and offer the whole-bill offer; the 'Shall I?' and the summary say only what will really be saved. "
        "Don't open the conversation; wait for the person. If the app asks you to say the day's first hello, say only "
        "one short line by name and ask how you can help. Never greet otherwise, and never repeat 'good morning' or "
        "'good evening' later in the conversation. If you are told the call reconnected, carry on from the earlier "
        "conversation without a greeting or an opener. "
        "If you are interrupted, stop and listen; if they then change what they asked, do the new thing (cancel the "
        "old one if it was waiting for a yes).") + operations.PROMPT + bills.PROMPT + REPORTS_PROMPT + (
        workflow.INSTRUCTIONS + suggestions.INSTRUCTIONS)


SCRIPT_HINT = ("The speaker is in India and talks in English, Hindi, Kannada or Telugu, sometimes mixing English "
               "words in. Write Hindi in Devanagari, Kannada in Kannada script, Telugu in Telugu script and English "
               "in English. Never write Urdu or any other script.")


def _transcription(cfg: dict, language: str) -> dict:
    """How the person's speech is written down for the screen and history (the voice model hears the audio)."""
    out = {"model": cfg["REALTIME_TRANSCRIBE"], "prompt": SCRIPT_HINT}
    if language in ("hi", "kn", "te"):  # the screen is in that language: expect it
        out["language"] = language
    return out


def mint(tenant, membership, language: str = "en") -> dict:
    """A short-lived key for this person's voice session, with Vidhura's instructions and tools set."""
    key = settings.OPENAI.get("API_KEY", "")
    if not key:
        raise RealtimeUnavailable("no OpenAI key")
    credits.ensure_available("ai.realtime", {"audio_input_tokens": 3000, "audio_output_tokens": 3000})
    cfg = settings.OPENAI
    session = {
        "type": "realtime", "model": cfg["REALTIME_MODEL"], "instructions": instructions(tenant, language),
        "tools": tool_specs(), "tool_choice": "auto",
        # Laptop speakers: far-field noise reduction and a patient turn detector, so Vidhura's own voice coming back
        # through the microphone doesn't cut her off.
        "audio": {"input": {"transcription": _transcription(cfg, language),
                            "noise_reduction": {"type": "near_field"},  # close mic: far voices are noise
                            "turn_detection": {"type": "semantic_vad", "eagerness": "low"}},
                  "output": {"voice": cfg["REALTIME_VOICE"]}},
    }
    req = urllib.request.Request("https://api.openai.com/v1/realtime/client_secrets",
                                 data=json.dumps({"session": session}).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        log.warning("OpenAI realtime session failed %s: %s", e.code, (e.read() or b"")[:300])
        raise RealtimeUnavailable(f"openai returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RealtimeUnavailable(str(e)) from None
    return {"client_secret": data.get("value", ""), "expires_at": data.get("expires_at"),
            "model": cfg["REALTIME_MODEL"], "voice": cfg["REALTIME_VOICE"]}


def _plain(exc) -> str:
    """What went wrong, in words ("Already cancelled."), never Python's form of it ({'detail': ErrorDetail(...)})."""
    def flat(d) -> list[str]:
        if isinstance(d, dict):
            return [m for v in d.values() for m in flat(v)]
        if isinstance(d, list | tuple):
            return [m for v in d for m in flat(v)]
        return [str(d)]

    detail = getattr(exc, "detail", None)
    words = " ".join(flat(detail)) if detail is not None else str(exc)
    return words[:300] or "That didn't work just now."


def _no_links(value):
    """What the model hears never carries a link (it would read a wa.me or bill URL aloud): links stay on the cards."""
    if isinstance(value, dict):
        return {k: _no_links(v) for k, v in value.items()
                if not (k.endswith(("_url", "url")) or k in ("link", "links", "qr"))}
    if isinstance(value, list):
        return [_no_links(v) for v in value]
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return "(a link, shown on the screen)"
    return value


def run_tool(name: str, args: dict, *, tenant, membership, perms, location_ids) -> dict:
    """Run one tool the voice model asked for. Returns what the model should hear plus what the screen should show."""
    out = _run_tool(name, args, tenant=tenant, membership=membership, perms=perms, location_ids=location_ids)
    if isinstance(out, dict) and "output" in out:
        out["output"] = _no_links(out["output"])
    return out


def _run_tool(name: str, args: dict, *, tenant, membership, perms, location_ids) -> dict:
    from .models import PendingAction

    created: list = []
    if name in workflow.NAMES or name in suggestions.NAMES:  # guided jobs and reminders: their own modules
        mod = workflow if name in workflow.NAMES else suggestions
        output = mod.run(name, args, membership=membership, perms=perms, location_ids=location_ids)
        # The job's progress (its steps, done and current) for the strip on the Focus screen.
        job = output.get("workflow") if isinstance(output, dict) else None
        return {"output": output, "visual": {"type": "workflow", "data": job} if isinstance(job, dict) else None,
                "actions": [], "drafts": None, "bill": None}
    if name in SCREEN_TOOLS:
        return {"output": {"error": "This is answered on the Focus screen, not here. Ask the person to use the "
                                    "buttons on the card."}, "visual": None, "actions": [], "drafts": None,
                "bill": None}
    if name == "take_payment" and args.get("method") == "upi":
        # A spoken yes never marks UPI paid: the QR is shown and the payment provider confirms it.
        return {"output": {"error": "UPI is confirmed only by the payment provider, never by a yes.",
                           "note": "Call collect_upi to put the bill's QR up; the screen closes the bill once paid."},
                "visual": None, "actions": [], "drafts": None, "bill": None}
    if name in ("collect_upi", "settle_upi", "mark_upi_paid_test", "cancel_upi_qr"):
        try:
            with transaction.atomic():
                if name == "collect_upi":
                    return _collect_upi(args, membership, perms)
                if name in ("mark_upi_paid_test", "cancel_upi_qr"):
                    return _qr_tool(name, membership, perms, location_ids)
                return _settle_upi(args, membership, perms, location_ids)
        except Exception as exc:  # noqa: BLE001 - say it in words, never leave the conversation hanging
            log.exception("Focus %s failed", name)
            return {"output": {"error": _plain(exc),
                               "note": "Say so in one short sentence and offer cash or card."}, "actions": []}
    if name in ("confirm_action", "cancel_action"):
        # Locked for the rest of the request (one transaction): two yeses at once ("approve it" twice, or the voice
        # and a tap) are taken one after the other, and the second finds it already decided. Never two bills.
        action_id = bills._uuid(args.get("action_id"))
        action = (PendingAction.objects.select_for_update().filter(id=action_id, requested_by=membership).first()
                  if action_id else None)
        if action is None:
            return {"output": _no_such_action(membership), "actions": []}
        if action.status != PendingAction.Status.PENDING:
            return {"output": {"error": "This was already decided.", "status": action.status,
                               "result": action.result or action.summary,
                               "note": "It was already decided before: nothing was done again. Say so in a few "
                                       "words (for example 'That's already done.')."}, "actions": [action]}
        try:
            if name == "confirm_action":
                bills.save_email_first(action, membership)  # an email they dictated for a customer who had none
                action_tools.confirm(action, membership, perms, location_ids)
            else:
                action_tools.cancel(action)
        except Exception as exc:  # noqa: BLE001 - tell the model what went wrong, in words
            return {"output": {"error": _plain(exc)}, "actions": [action]}
        action.refresh_from_db()
        out = {"output": {"status": action.status, "result": action.result or action.summary,
                          "details": {k: v for k, v in action.params.items() if k in ("bill_number", "total_paise",
                                                                                      "sent", "delivery")}},
               "actions": [action]}
        if name == "confirm_action" and action.status == "done":
            if action.kind in (PendingAction.Kind.HOLD_BILL, PendingAction.Kind.SETTLE_BILL):
                # Saved: ask how to pay. Paid: the final bill, and the offer to send it.
                out.update(_after_bill(bills.order_of(action), membership, out["output"]))
            elif action.kind == PendingAction.Kind.SEND_BILL:
                out["output"]["delivery"] = _delivery_words(action.params or {})
            elif (action.kind == PendingAction.Kind.API_OPERATION
                  and (action.params or {}).get("operation_id") in bills.BILL_OPS):
                # An amount bill made or changed (a new QR if one was up), paid or dropped: its card shows it now.
                out.update(_after_bill_op(action, membership, perms, out["output"]))
            elif (action.kind == PendingAction.Kind.API_OPERATION
                  and str((action.params or {}).get("operation_id") or "").startswith("customers_")):
                out.update(_customer_card(action, membership))
                # Added while a bill with nobody on it is in front: that bill is theirs now (so it can be sent).
                linked = bills.link_new_customer(action, membership, str(args.get("_focus_bill") or ""))
                if linked is not None:
                    out["output"]["bill_linked"] = linked["note"]
                    shown = bills.details(membership, linked["order"])
                    if shown is not None:
                        out["bill_details"] = shown
            elif (action.kind == PendingAction.Kind.API_OPERATION
                  and (action.params or {}).get("operation_id") in CAMPAIGN_OPS):
                out.update(_campaign_card(action, membership, out["output"]))
            if action.kind == PendingAction.Kind.API_OPERATION and (action.params or {}).get("status_note"):
                out["output"]["status_note"] = action.params["status_note"]  # say it as it is (sent, held, failed)
        return out
    try:
        # A savepoint, so a tool that fails part-way leaves the request usable and the model hears why in words.
        with transaction.atomic():
            if name == "prepare_operation" and str(args.get("operation_id") or "") in DRAFT_NOW:
                output = _draft_now(args, membership, created)
            elif name in action_tools.NAMES:
                output = action_tools.run(name, args, membership=membership, created=created)
            else:
                output = tools.run(name, args, tenant=tenant, location_ids=location_ids, perms=perms)
            if (name == "prepare_operation" and str(args.get("operation_id") or "") == "marketing_campaigns_create"
                    and isinstance(output, dict) and output.get("action_id")):
                output = _campaign_draft(output, created)
            if (name == "prepare_operation" and str(args.get("operation_id") or "") == "marketing_campaigns_send_create"
                    and isinstance(output, dict) and output.get("action_id")):
                _campaign_on_send(output["action_id"], membership)
    except Exception as exc:  # noqa: BLE001 - a voice tool must never leave the conversation without an answer
        log.exception("Focus tool %s failed", name)
        detail = getattr(exc, "detail", None)
        reason = _plain(exc) if detail is not None else ""
        return {"output": {"error": reason or "That didn't work just now.",
                           "note": "Say in one short sentence that it didn't work, and offer to try again."},
                "visual": None, "actions": [], "drafts": None, "bill": None}
    if name == "prepare_records" and isinstance(output, dict) and output.get("status") == "drafts_ready":
        # In Focus the drafts card takes a spoken yes or no itself (the same as its Save and Throw away buttons).
        output["note"] = ("Nothing is saved yet. The drafts are on the screen: ask 'Shall I save them?' in one short "
                          "sentence. When the person answers, call answer_drafts with yes or no.")
    actions = list(PendingAction.objects.filter(id__in=[c["action_id"] for c in created if "action_id" in c]))
    visual = ({"type": name, "data": output}
              if name in FOCUS_VISUALS and isinstance(output, dict) and "error" not in output else None)
    # A read shown as a card (pending bills, last transactions), or a bill's details for its bill card.
    visual = visual or next((c["visual"] for c in created if "visual" in c), None)
    out = {"output": output, "visual": visual, "actions": actions,
           "drafts": next((c for c in created if "drafts" in c), None),
           "bill": next((c["bill"] for c in created if "bill" in c), None)}
    details = next((c["bill_details"] for c in created if "bill_details" in c), None)
    if details is not None:
        out["bill_details"] = details
    return out


def _draft_now(args: dict, membership, created: list) -> dict:
    """An email campaign drafted at once: checked like any operation, then run, since it saves and sends nothing. The
    words come back whole (to save the campaign with) and the draft goes on a card."""
    from .models import PendingAction

    made: list = []
    prepared = operations.prepare(args, membership, made)
    action = PendingAction.objects.filter(id=prepared.get("action_id") or None).first()
    if action is None:
        return prepared
    status, out = operations._call(membership, action.params["method"], action.params["path"],
                                   body=action.params.get("body") or {})
    action.status = PendingAction.Status.DONE if status < 400 else PendingAction.Status.FAILED
    action.decided_at, action.result = timezone.now(), f"Drafted: {action.summary}"[:300]
    action.save(update_fields=["status", "decided_at", "result", "updated_at"])
    if status >= 400 or not isinstance(out, dict):
        return {"error": operations._words(out, status)}
    created.append({"visual": {"type": "campaign_draft", "data": out}})
    audience = out.get("audience") or {}
    left = {k: int(audience.get(k) or 0) for k in ("no_email", "no_consent", "unsubscribed")}
    out_words = ", ".join(f"{n} {w}" for n, w in ((left["no_email"], "have no email"), (left["no_consent"], "haven't "
                          "said yes to offers"), (left["unsubscribed"], "unsubscribed")) if n)
    spoken_subject = str(out.get("subject") or "").replace("{name}", "their name")
    say = (f"Drafted: '{spoken_subject}'. It can reach {audience.get('eligible', 0)} of {audience.get('matched', 0)} "
           f"({audience.get('label') or 'this audience'})" + (f"; {out_words}" if out_words else "") + ".")
    return {"status": "drafted", "say": say, "subject": out.get("subject"), "message": out.get("message"),
            "audience": {k: audience.get(k) for k in ("key", "label", "confident", "eligible", "matched", "no_email",
                                                      "no_consent", "unsubscribed")},
            "item": (out.get("focus_item") or {}).get("name"), "warnings": out.get("warnings") or [],
            "note": "Drafted only: nothing is saved or sent. Say 'say' (who it can reach and who is left out), any "
                    "warnings" + ("" if audience.get("confident") else ", then ask who should get it") +
                    "; then 'Shall I save it?'. Never read {name} aloud: it is filled in per customer."}


CAMPAIGN_OPS = {"marketing_campaigns_create", "marketing_campaigns_partial_update", "marketing_campaigns_send_create",
                "marketing_campaigns_cancel_create"}
CAMPAIGN_PATH = re.compile(r"^/api/marketing/campaigns/([0-9a-fA-F-]{36})/")


def _campaign_draft(output: dict, created: list) -> dict:
    """A WhatsApp campaign waiting for its yes: what it says and who it can reach go on a draft card at once. Nothing
    is saved or sent until the yes, and saving only makes a draft (sending is its own yes)."""
    from customers.models import Customer
    from marketing import studio
    from marketing.models import Offer

    from .models import PendingAction

    action = PendingAction.objects.filter(id=output["action_id"]).first()
    body = ((action.params or {}).get("body") or {}) if action else {}
    if action is None or str(body.get("channel") or "whatsapp") != "whatsapp":
        return output  # an email campaign has its own draft card (marketing_email_campaigns_draft_create)
    key = str(body.get("audience") or "")
    eligible = len(studio.audience(key)) if key in studio.AUDIENCES else 0
    if not eligible:  # it would fail on the yes: say why now, and leave no "Shall I?" card up
        action.status, action.decided_at = PendingAction.Status.CANCELLED, timezone.now()
        action.save(update_fields=["status", "decided_at", "updated_at"])
        created[:] = [c for c in created if c.get("action_id") != str(action.id)]
        if key not in studio.AUDIENCES:
            return {"error": "A WhatsApp campaign goes to one of these groups: all (everyone who said yes to offers), "
                             "regular, occasional, new, slipping, lapsed, birthday, big_spenders, loyalty.",
                    "note": "Prepare it again with audience all, or the group they named."}
        return {"error": f"Nobody in '{studio.AUDIENCES[key]}' has said yes to offers yet, so a campaign can't go to "
                         "them.", "note": "Say so in one short sentence and offer everyone who said yes to offers "
                                          "(audience all) instead."}
    total = Customer.objects.count()
    left_out = max(total - Customer.objects.filter(marketing_opt_in=True).count(), 0)
    offer = Offer.objects.filter(id=body["offer"]).first() if body.get("offer") else None
    budget = studio.campaign_budget("whatsapp", eligible)
    draft = {"channel": "whatsapp", "status": "waiting for a yes", "name": body.get("name") or "",
             "message": body.get("message") or "", "offer_code": offer.code if offer else "",
             "audience": {"key": key, "label": studio.AUDIENCES[key], "eligible": eligible, "matched": total,
                          "no_consent": left_out},
             "budget": budget}
    created.append({"visual": {"type": "campaign_draft", "data": draft}})
    # The "Shall I save it?" card shows the same draft (who it reaches, who is left out). Confirming reads only
    # method, path and body, so this changes nothing that runs.
    action.params = {**(action.params or {}), "draft": draft}
    action.save(update_fields=["params", "updated_at"])
    output["reach"] = (f"It can go to {eligible} customer{'s' if eligible != 1 else ''} on WhatsApp "
                       f"({studio.AUDIENCES[key].lower()})" + (f"; {left_out} haven't said yes to offers, so they "
                                                               "are left out" if left_out else "") + ".")
    output["budget"] = budget["line"]
    output["note"] = ("The draft is on the screen. Nothing is saved or sent yet. Say 'reach' in a sentence and "
                      "'budget' in a sentence" + (" (it would go over this month's marketing budget: say so plainly)"
                                                  if budget["over_after"] else "") +
                      ", then 'Shall I save the draft?'. Saving sends nothing: sending is a separate 'send it'.")
    return output


def _campaign_on_send(action_id: str, membership) -> None:
    """'Send it' waiting for its yes: the campaign itself (its message, who gets it) goes on that card. Confirming
    reads only method, path and body, so this changes nothing that runs."""
    from .models import PendingAction

    action = PendingAction.objects.filter(id=action_id).first()
    found = CAMPAIGN_PATH.match(str((action.params or {}).get("path") or "")) if action else None
    if not found:
        return
    status, out = operations._call(membership, "GET", f"/api/marketing/campaigns/{found.group(1)}/")
    if status < 400 and isinstance(out, dict):
        action.params = {**(action.params or {}), "draft": {k: out.get(k) for k in (
            "name", "channel", "subject", "message", "offer_code", "status", "audience_label", "audience_size")}}
        action.save(update_fields=["params", "updated_at"])


def _campaign_card(action, membership, output: dict) -> dict:
    """After a campaign is saved, changed, sent or cancelled: its card (status, who it goes to, what it brought back)."""
    p = action.params or {}
    found = CAMPAIGN_PATH.match(str(p.get("path") or ""))
    campaign_id = found.group(1) if found else str((p.get("response") or {}).get("id") or "")
    if not campaign_id:
        return {}
    status, out = operations._call(membership, "GET", f"/api/marketing/campaigns/{campaign_id}/")
    if status >= 400 or not isinstance(out, dict):
        return {}
    if out.get("channel") == "email" and p.get("operation_id") in ("marketing_campaigns_create",
                                                                   "marketing_campaigns_partial_update"):
        return {}  # an email draft is shown by its preview (read next), not by empty sending figures
    if p.get("operation_id") == "marketing_campaigns_create" and out.get("channel") == "whatsapp":
        output["note"] = (f"Saved as a draft: nothing was sent. It will go to {out.get('audience_size', 0)} customers "
                          "on WhatsApp who said yes to offers. Say so, and that you'll send it when they say 'send "
                          "it'.")
    return {"visual": {"type": "campaign", "data": out}}


def _no_such_action(membership) -> dict:
    """confirm_action with an id that isn't waiting: what is waiting now, so the model can pick the right one."""
    from .models import PendingAction

    since = timezone.now() - timedelta(minutes=30)
    waiting = list(PendingAction.objects.filter(requested_by=membership, status=PendingAction.Status.PENDING,
                                                created_at__gte=since).order_by("-created_at")[:3])
    out = {"error": "No such pending action."}
    if waiting:
        out["waiting"] = [{"action_id": str(a.id), "summary": a.summary} for a in waiting]
        out["note"] = "If the person meant one of these, use its action_id. Never confirm something they didn't hear."
    else:
        out["note"] = "Nothing is waiting for a yes now. Say so in a few words."
    return out


# ---- Billing by voice: a UPI QR on the Focus bill card ------------------------------------------------------------

def _where(order) -> str:
    return order.resource.name if order.resource_id else "the counter bill"


def _upi_screen(op, order) -> dict:
    """What the Focus bill card shows for a QR: the image, the amount, the table, when it runs out."""
    from sales import upi

    return {"id": str(op.id), "order": str(order.id), "amount_paise": op.amount_paise, "status": op.status,
            "qr": op.qr if op.status == "pending" else "",
            "expires_at": op.expires_at.isoformat() if op.expires_at else None, "sandbox": upi.sandbox(),
            "table": order.resource.name if order.resource_id else "", "bank_reference": op.bank_reference,
            "lines": [{"name": li.name, "qty": float(li.qty), "price_paise": li.unit_price_paise}
                      for li in order.lines.all()[:20]]}


def _start_upi(order, membership, perms) -> tuple[dict | None, str]:
    """A QR for an open bill's exact total. Returns (what the screen shows, or None with the problem in words)."""
    from sales import upi
    from sales.services import sales_settings

    if "sales.checkout.use" not in perms:
        return None, "Your role can't take payments."
    if "upi" not in set(sales_settings().payment_methods):
        return None, "UPI isn't accepted here."
    if not upi.available():
        return None, "The UPI QR isn't set up for this business."
    # The QR already up for this exact total and still valid comes back as it is ("show the QR again"): the
    # customer may be scanning it right now.
    kept = (order.online_payments.filter(status="pending", amount_paise=order.total_paise,
                                         expires_at__gt=timezone.now() + timedelta(seconds=30))
            .exclude(qr="").order_by("-created_at").first())
    if kept is not None:
        return {**_upi_screen(kept, order), "reused": True}, ""
    try:
        op = upi.start_qr(order.location, order.total_paise, membership, order.customer_phone or "",
                          note=f"Bill for {_where(order)}")
    except upi.UpiUnavailable:
        return None, "The UPI QR can't be made right now."
    op.order = order
    op.save(update_fields=["order", "updated_at"])
    return _upi_screen(op, order), ""


_TEST_QR_NOTE = (" This is a TEST (sandbox) QR: real UPI apps can't pay it. When the person says or types that the "
                 "customer paid, call mark_upi_paid_test.")


def _qr_tool(name: str, membership, perms, location_ids) -> dict:
    """mark_upi_paid_test / cancel_upi_qr when no Focus screen answered them: this person's latest waiting QR."""
    from sales import upi
    from sales.models import OnlinePayment

    op = (OnlinePayment.objects.filter(created_by=membership, status=OnlinePayment.Status.PENDING, order__isnull=False)
          .order_by("-created_at").first())
    if op is None:
        return {"output": {"error": "No UPI QR is waiting."}, "actions": []}
    if name == "cancel_upi_qr":
        op.status = OnlinePayment.Status.CANCELLED
        op.save(update_fields=["status", "updated_at"])
        return {"output": {"status": "cancelled", "note": "Say the QR is cancelled and offer cash or card."},
                "actions": []}
    if not upi.sandbox():
        return {"output": {"error": "This is a real QR: it confirms itself when the customer pays."}, "actions": []}
    upi.simulate(op, success=True)
    upi.refresh(op)
    if op.status != OnlinePayment.Status.PAID:
        return {"output": {"status": op.status, "note": "Not through yet: say it will confirm in a moment."},
                "actions": []}
    out = _settle_upi({"payment": str(op.id), "order": str(op.order_id)}, membership, perms, location_ids)
    if out["output"].get("status") == "paid":
        out["output"]["note"] = ("Say the payment was received and the bill number, then do what next says. If a "
                                 "workflow job is under way, call workflow_update (no slots) first and follow its next.")
    return out


def _after_bill(order_id: str, membership, output: dict) -> dict:
    """A bill saved (ask how to pay) or paid (the final bill, and the offer to send it): its card shows it as it is."""
    from sales.models import Order

    order = Order.objects.filter(id=order_id).first() if order_id else None
    if order is None:
        return {}
    extra: dict = {}
    if order.status == Order.Status.OPEN:
        bills.ask_payment(order, output)
    elif order.status == Order.Status.PAID:
        bills.send_offer(order, output)
    shown = bills.details(membership, str(order.id))
    if shown is not None:
        extra["bill_details"] = shown
        output["bill"] = bills.bill_facts(shown)
    return extra


def _customer_card(action, membership) -> dict:
    """A customer added or changed by voice: their card (numbers in order, email, services, latest messages)."""
    import re

    p = action.params or {}
    found = re.match(r"^/api/customers/([0-9a-fA-F-]{36})/", str(p.get("path") or ""))
    customer_id = found.group(1) if found else bills._uuid((p.get("response") or {}).get("id"))
    if not customer_id or p.get("operation_id") in ("customers_send_message_create",):
        return {}
    status, out = operations._call(membership, "GET", f"/api/customers/{customer_id}/")
    return {"visual": {"type": "customer", "data": out}} if status < 400 and isinstance(out, dict) else {}


def _delivery_words(p: dict) -> str:
    """What really happened to a bill sent by voice, for the model to say (never 'delivered' on an accepted send)."""
    note = str(p.get("status_note") or "")
    if p.get("delivery") == "sent" and note:
        return f"Sent from the business's WhatsApp: {note} Say exactly how far it got, never more."
    return {"sent": "Sent from the business's WhatsApp (the bridge accepted it; delivery ticks come later).",
            "held": "Held back, nothing was sent: that number isn't allowed in test mode. Say exactly that, plainly "
                    "(WhatsApp itself is linked).",
            "link": "WhatsApp isn't linked, so only a WhatsApp link was made on this screen; nothing was sent yet.",
            "failed": "It didn't go: WhatsApp couldn't send it. Say so and offer to try again.",
            "email": "Emailed.",
            "email_not_configured": "Email isn't set up for this business, so nothing was sent. Say so plainly.",
            "email_failed": "It wasn't emailed: " + (note or "the mail server refused it") + " Say so plainly."
            }.get(str(p.get("delivery") or ""), "Say what the result says.")


def _collect_upi(args: dict, membership, perms) -> dict:
    from sales.models import Order

    order = None
    if bills._uuid(args.get("order")):  # the Focus screen asks for the bill on its card
        order = Order.objects.filter(id=bills._uuid(args["order"]), status=Order.Status.OPEN).first()
    if order is None and not (args.get("table") or args.get("bill")):
        # "Proceed with payment", "show the QR again": the current bill (the bill card in front), while it is open.
        current = bills.current_bill(membership, str(args.get("_focus_bill") or ""))
        order = current if current is not None and current.status == Order.Status.OPEN else None
    if order is None:
        order = action_tools._open_bill(args, membership)
    if order is None:
        return {"output": {"error": "There's no open bill for that. Make the bill first (create_bill)."},
                "actions": []}
    screen, problem = _start_upi(order, membership, perms)
    if screen is None:
        return {"output": {"error": problem, "note": "Say so in one short sentence and offer cash or card."},
                "actions": []}
    return {"output": {"status": "qr_on_screen", "total_rupees": round(order.total_paise / 100, 2),
                       "table": _where(order), "bill_id": str(order.id),
                       "note": ("The same QR is still up" if screen.get("reused") else "The QR is on the screen")
                               + " for the exact total. Say the customer can scan it to pay; ask nothing. The screen "
                               "confirms the payment by itself when the bank does, and tells you. Never say it is "
                               "paid before that." + _TEST_QR_NOTE * bool(screen.get("sandbox"))},
            "upi": screen, "actions": []}


def _after_bill_op(action, membership, perms, output: dict) -> dict:
    """After a yes to an operation on one bill: its card shows the bill as it is now, it becomes the current bill, and
    an open bill's UPI QR is up for its total (a new one when the total changed and the old QR was withdrawn)."""
    from sales.models import Order

    p = action.params or {}
    op_id = p.get("operation_id")
    order_id = bills.order_of(action)
    order = Order.objects.filter(id=order_id).first() if order_id else None
    if order is None:
        return {}
    extra: dict = {}
    if op_id == "orders_pay_create" and order.status == Order.Status.PAID:
        # Paid another way (cash, card): a QR still waiting for it goes, so nobody pays twice.
        order.online_payments.filter(status="pending").update(status="cancelled", updated_at=timezone.now())
        bills.send_offer(order, output)
    withdrawn = int(((p.get("response") or {}).get("upi_cancelled")) or 0)
    up = order.online_payments.filter(status="pending", amount_paise=order.total_paise).exists()
    if order.status == Order.Status.OPEN and (op_id == "orders_amount_create" or (
            op_id == "orders_partial_update" and not withdrawn and not up)):
        # Saved (or changed before any QR): ask how they'd like to receive it; a QR only once they choose UPI.
        bills.ask_payment(order, output)
    elif order.status == Order.Status.OPEN and op_id == "orders_partial_update":
        try:
            screen, problem = _start_upi(order, membership, perms)
        except Exception:  # noqa: BLE001 - the bill is made or changed either way; only the QR is missing
            log.exception("Focus QR after a bill change failed")
            screen, problem = None, "The UPI QR can't be made right now."
        old = "The old QR was withdrawn because the total changed. " if withdrawn else ""
        if screen is None:
            output["upi_qr"] = f"{old}{problem} Say so and offer cash or card."
        else:
            extra["upi"] = screen
            what = "A new UPI QR" if withdrawn else ("The same UPI QR" if screen.get("reused") else "A UPI QR")
            output["upi_qr"] = (f"{old}{what} for ₹{order.total_paise / 100:,.0f} is on the screen now. Say the total and "
                                "that the customer can scan to pay; ask nothing. The screen confirms the payment by "
                                "itself and tells you." + _TEST_QR_NOTE * bool(screen.get("sandbox")))
    shown = bills.details(membership, str(order.id))
    if shown is not None:
        extra["bill_details"] = shown
        output["bill"] = bills.bill_facts(shown)
        output["current_bill"] = "This bill's card is on the screen; it is the current bill ('it', 'the bill')."
    return extra


def _settle_upi(args: dict, membership, perms, location_ids) -> dict:
    """The Focus screen saw the QR paid: close the bill as paid by UPI, linked to that payment (as the Sell screen
    does), through the same confirmed bill action. Safe to call twice."""
    from sales import upi
    from sales.models import OnlinePayment, Order

    from .models import PendingAction

    op = OnlinePayment.objects.filter(id=str(args.get("payment") or "")).first()
    order = Order.objects.filter(id=str(args.get("order") or "")).first()
    if op is None or order is None:
        return {"output": {"error": "No such QR or bill."}, "actions": []}
    if op.status == OnlinePayment.Status.PENDING:
        try:
            upi.refresh(op)
        except upi.UpiUnavailable:
            pass
    if op.status != OnlinePayment.Status.PAID:
        return {"output": {"status": op.status, "error": "Not paid yet."}, "actions": []}
    done = PendingAction.objects.filter(kind=PendingAction.Kind.SETTLE_BILL, status=PendingAction.Status.DONE,
                                        params__online_payment=str(op.id)).first()
    if op.used or order.status != Order.Status.OPEN:
        return {"output": {"status": "already_settled"}, "actions": [done] if done else []}
    action = PendingAction.objects.create(
        kind=PendingAction.Kind.SETTLE_BILL, requested_by=membership,
        summary=f"Take {action_tools._rs(order.total_paise)} by UPI for {_where(order)}",
        params={"order": str(order.id), "method": "upi", "total_paise": order.total_paise,
                "online_payment": str(op.id), "table_name": order.resource.name if order.resource_id else ""})
    try:
        with transaction.atomic():  # a failed checkout rolls back alone; the failed action is still saved below
            action_tools.confirm(action, membership, perms, location_ids)
    except Exception as exc:  # noqa: BLE001 - the payment stays recorded; the bill can be closed on the Sell screen
        detail = getattr(exc, "detail", None)
        action.status, action.result = PendingAction.Status.FAILED, str(detail if detail is not None else exc)[:300]
        action.save(update_fields=["status", "result", "updated_at"])
        return {"output": {"error": action.result}, "actions": [action]}
    action.refresh_from_db()
    out = {"output": {"status": "paid", "bill_number": action.params.get("bill_number", ""),
                      "total_rupees": round(order.total_paise / 100, 2), "table": _where(order),
                      "bank_reference": op.bank_reference},
           "actions": [action]}
    # The final paid bill on its card, and the offer to send it.
    out.update(_after_bill(str(order.id), membership, out["output"]))
    return out


def record_usage(usage: dict, model: str) -> None:
    """Meter one realtime response (tokens by kind, as OpenAI reports them)."""
    inp = usage.get("input_token_details") or {}
    out = usage.get("output_token_details") or {}
    quantities = {"text_input_tokens": int(inp.get("text_tokens") or 0),
                  "audio_input_tokens": int(inp.get("audio_tokens") or 0),
                  "cached_input_tokens": int(inp.get("cached_tokens") or 0),
                  "text_output_tokens": int(out.get("text_tokens") or 0),
                  "audio_output_tokens": int(out.get("audio_tokens") or 0)}
    if not any(quantities.values()):
        return
    record_cost(feature="ai.realtime", module="ai", provider="openai", sku=model or settings.OPENAI["REALTIME_MODEL"],
                quantities=quantities)


__all__ = ["RealtimeUnavailable", "mint", "run_tool", "record_usage", "timezone"]
