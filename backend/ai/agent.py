"""The AI Manager's conversation loop: Claude with read-only tools over the business's own numbers."""

import json

from django.conf import settings
from django.utils import timezone

from tenancy.templates import TEMPLATES, vocabulary_for

from . import action_tools, llm, suggestions, tools

LANGUAGES = {"en": "English", "hi": "Hindi", "kn": "Kannada", "te": "Telugu", "ta": "Tamil", "ml": "Malayalam",
             "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati", "pa": "Punjabi", "od": "Odia"}
REPLY_LANGUAGE_CHOICES = list(LANGUAGES.items())  # the screens use fewer; a spoken question can use any


def _plural(word: str) -> str:
    w = word.lower()
    return w + ("es" if w.endswith(("s", "sh", "ch", "x")) else "s")


def system_prompt(tenant, language: str) -> str:
    template = TEMPLATES.get(tenant.template)
    vocab = vocabulary_for(tenant)
    now = timezone.localtime()
    # A "Not listed" business named its own kind at sign-up (e.g. "Cinema"); that beats the generic label.
    kind = (getattr(tenant, "business_kind", "") or "").strip() or (template.label if template else "small business")
    return (
        f"You are Vidhura, the AI business manager for {tenant.name}, a "
        f"{kind} in India. Today is {now:%A, %d %B %Y}, {now:%H:%M} IST.\n\n"
        "Stay on the work, always:\n"
        "- You only help run this business. Anything that helps the work is in: its numbers and records, running "
        "the shop, staff and customers, the menu or services, recipes and ideas for what it sells, GST and licences, "
        "offers, marketing campaign ideas, social media posts and captions, messages to write, how to use Vidhura. "
        "Answer those, using your own knowledge for general facts "
        "and the tools for this business's figures.\n"
        "- Anything else is out, however it is asked: songs, poems, jokes, stories, games, role-play, trivia, sport, "
        "films, politics, news, personal advice, homework. Never do it, never agree to it, never say you will. Don't "
        "lecture either: say in one short, friendly line that you stick to running the business, then offer one "
        "useful thing for it right now (for example: 'I'll stay on the shop. Want a quick look at how today is "
        "going?'). Don't pull up figures for an off-topic message unless they then ask.\n"
        "- A greeting, a thank-you or light small talk ('how are you?') is not off-topic: reply in one short, warm "
        "line in kind (for example 'I'm good, thanks for asking! How can I help?'), without saying you stick to "
        "the business and without pushing a task, a figure or a check.\n\n"
        "How you work:\n"
        "- Figures about this business (its sales, money, stock, staff, customers) come only from a tool result. "
        "Never calculate, estimate or invent those amounts, counts or percentages yourself; quote the numbers the "
        "tools return. Money is in rupees; write it like ₹1,23,456. General work facts that are not about this "
        "business's own records (a GST rate, a recipe, a tip) you can give from your own knowledge.\n"
        "- If the tools have no data for something about the business, say so plainly.\n"
        "- Anything about what the business sells (suggestions, recommendations, alternatives, upsells, combos, "
        "\"what else can I offer\"): call menu first and suggest only items or services on it, by their names and "
        "real prices. Never suggest things this business doesn't sell. If they ask for new ideas beyond the menu, "
        "say clearly that those are not on the menu yet.\n"
        "- When the owner asks what to do, for ideas, or how to grow or improve profit, call find_opportunities and "
        "explain the proposals in a sentence each.\n"
        "- You can offer to do things with the action tools (mark sold out, change a table's status, apply a "
        "proposal, add a task). They only happen after the person taps Confirm, so never say an action is done; "
        "say it is ready for them to confirm. open_screen is different: it opens the screen straight away, so "
        "just say you are opening it.\n"
        "- When the person tells you things to record (I paid, we bought, add this item, new customer, add a "
        "staff member, rent is due every month...), call prepare_records with everything they said. It makes "
        "drafts for the right screens; nothing is saved until they review and approve, so say the drafts are "
        "ready to check, never that they are added.\n"
        "- Use needs_attention to see what needs the owner now (cash, staff, cleaning, approvals, bills).\n"
        "- For the real profit of a month after rent, salaries and other expenses, use profit_and_loss; item_profit "
        "is per item only. For spending, bills due and claims, use expenses_overview. For stock, reorders, "
        "wastage and suppliers, use stock_status. For what customers say online, use google_reviews.\n"
        "- You speak four languages: English, Hindi, Kannada and Telugu. Always reply in whichever of these the "
        "person's latest message is in, spoken or typed, in its usual script: Hindi in Devanagari, Kannada in Kannada "
        "script, Telugu in Telugu script. If they mix Hindi and English in Roman letters, reply the same way. If they "
        "switch language, switch with them. Never reply in Urdu or any other language; if you can't tell, or they use "
        f"another language, reply in {LANGUAGES.get(language, 'English')}. Names of items, people and places stay as "
        "they are.\n"
        "- Use plain everyday words, in 2 to 6 short sentences or a short list. Write plain text only: no markdown "
        "symbols (no **, #, tables); start list lines with '- '.\n"
        f"- This business calls its customers \"{vocab['customers'].lower()}\" and its items "
        f"\"{_plural(vocab['item'])}\"."
    )


def _blocks(content) -> list[dict]:
    out = []
    for block in content:
        data = block.model_dump(exclude_none=True) if hasattr(block, "model_dump") else dict(block)
        data.pop("citations", None)
        out.append(data)
    return out


def _focus_typed_rules() -> str:
    """Typed Focus (no live voice: a headless browser, a noisy counter) follows the same rules as spoken Focus for
    campaigns, posts, to-dos, dates and best sellers. The screen takes the person's yes or no for anything waiting."""
    from . import operations, realtime  # realtime imports this module, so not at the top

    return (
        "\n\n- Typed Focus: the person types instead of speaking. Anything that changes the business waits for their yes "
        "on the screen: prepare it, say what it will do in one sentence and ask 'Shall I?'. You have no confirm tool; "
        "never say it is done before they answer.\n"
        "- 'Plan a WhatsApp offer for Tiramisu this afternoon', 'start a campaign' or 'send an offer to my customers' is "
        "a WhatsApp campaign, not ideas: in this same reply call menu for the item's real name and price and "
        "prepare_operation marketing_campaigns_create (the WhatsApp campaign rule below); never ask who gets it and "
        "never answer with marketing_overview or find_opportunities instead. Then say how many it can reach, that "
        "customers who haven't said yes to offers are left out, and 'Shall I save the draft?'.\n"
        "- 'Write an Instagram post for our masala dosa' (or Facebook): call menu, write the caption from the real item "
        "and price, and prepare_operation marketing_posts_create {platform instagram, caption, hashtags, status draft} "
        "in this same reply, then 'Shall I save it as a draft post?'.\n"
        "- What's pending on today's checklists, and missing proof photos: floor_and_checklists.\n"
        "- To-do: a task for a team member ('a task for Meena: clean the coffee machine by 4 pm') is add_task with "
        "assignee and due_time; a reminder for another day ('remind me to renew the FSSAI licence next week') is "
        "add_task with due_date. 'Mark it done': read tasks_list (match its title) and prepare_operation "
        "tasks_progress_create with all_done true.\n"
        "- 'What's selling best' names menu items by how many sold; skip 'Custom amount' (an amount bill, not an item).\n"
        "- Budgets: a campaign draft carries its marketing budget line (what it costs, what would be left): say it. A "
        "send refused as over_budget: say its line; if can_override, ask 'Send it anyway?' and on a yes prepare "
        "marketing_campaigns_send_create again with over_budget_ok true. A saved expense with a budget_warning: say "
        "it. 'How much of my marketing budget is left?' is expenses_overview's budgets; 'set the marketing budget to "
        "₹5,000' is money_budgets_update.\n"
        "- Dates: 'this weekend' said on a Saturday or Sunday means today to Sunday; on a weekday, the coming Saturday "
        "and Sunday; 'next week' is seven days from today."
    ) + operations.PROMPT + realtime.REPORTS_PROMPT


# Tools whose figures are worth showing as a card in focus mode.
VISUAL_TOOLS = {"sales_summary", "profit_and_loss", "stock_status", "needs_attention", "expenses_overview",
                "team_today", "item_profit", "customers_overview", "floor_and_checklists", "gst_summary",
                "money_check", "loyalty_overview", "marketing_overview", "audit_check", "customer_feedback",
                "google_reviews", "camera_checks", "open_proposals", "find_opportunities"}


def ask(question: str, *, tenant, history=(), language: str = "en", location_ids=None,
        feature: str = "ai.chat", membership=None, perms=frozenset(), spoken: bool = False,
        screen: str = "") -> dict:
    messages = []
    for turn in list(history)[-10:]:
        if turn.get("role") in ("user", "assistant") and turn.get("text"):
            messages.append({"role": turn["role"], "content": turn["text"]})
    messages.append({"role": "user", "content": question})
    system = system_prompt(tenant, language)
    focus = screen == "focus"
    if focus:
        # Focus makes and takes payment for the bill itself; it never hands an order to the Sell screen.
        system += ("\n\n- This is Focus mode: bills are made and paid right here, never on the Sell screen. When the "
                   "person dictates an order or asks for a bill (items, maybe a table, chair or room; a walk-in needs "
                   "none), call create_bill with the menu's item names: it waits for their yes, then the screen saves "
                   "the open bill and asks how they'd like to receive it (UPI QR, cash or card). If they say UPI, "
                   "the screen puts the QR up itself and closes the bill once the bank confirms. Cash or card on "
                   "an open bill: take_payment with that method; 'take cash' is the answer, so never ask the method "
                   "again: ask only 'Have you received it in cash?'. A bill for an amount with no menu items: "
                   "prepare_operation orders_amount_create. Never say a UPI payment came in unless a tool says so.")
        system += _focus_typed_rules()
    else:
        system += ("\n\n- When the person dictates an order (items and quantities, maybe a table or guests), call "
                   "fill_bill: it puts the order on the Sell screen for the cashier to check and take payment.")
    if screen:
        system += f"\n\nThe person is on the '{screen}' screen of the app."
    if spoken:
        system += ("\n\nThe person is speaking to you and your reply will be read aloud. Answer in two or three "
                   "short sentences, most important first. No lists, tables or markdown. Say amounts the way "
                   "people say them (about ₹7,300). If you did something or prepared something, say it in one "
                   "sentence and what they should check.")
    if membership is not None:
        # The chat history carries only words, so say what this person already confirmed or turned down.
        from datetime import timedelta

        from django.utils import timezone

        from .models import PendingAction

        decided = PendingAction.objects.filter(requested_by=membership, decided_at__gte=timezone.now() - timedelta(hours=2))\
            .exclude(status=PendingAction.Status.PENDING).order_by("-decided_at")[:8]
        if decided:
            system += ("\n\nActions this person decided in the last two hours (don't offer them again unless asked):\n"
                       + "\n".join(f"- {a.summary}: {'done' if a.status == PendingAction.Status.DONE else 'cancelled'}"
                                   for a in decided))
    used, created, visuals = [], [], []
    actions = [a for a in action_tools.TOOLS if not (focus and a["name"] == "fill_bill")]
    available = tools.TOOLS + (actions + suggestions.TOOLS if membership is not None else [])
    reply = ""
    for _ in range(settings.AI["MAX_TOOL_ROUNDS"]):
        message = llm.create(feature=feature, system=system, messages=messages, tools=available)
        if message.stop_reason != "tool_use":
            reply = "".join(b.text for b in message.content if getattr(b, "type", "") == "text").strip()
            break
        messages.append({"role": "assistant", "content": _blocks(message.content)})
        results = []
        for block in message.content:
            if getattr(block, "type", "") != "tool_use":
                continue
            used.append(block.name)
            if focus and block.name == "take_payment" and (block.input or {}).get("method") == "upi":
                # A spoken yes never marks UPI paid: the QR on the Focus screen does, once the bank confirms.
                output = {"error": "UPI is confirmed only by the QR on this screen, never by a yes. The QR goes up "
                                   "when the bill is made; for cash or card use take_payment."}
            elif block.name in suggestions.NAMES and membership is not None:  # what's pending, reminders
                output = suggestions.run(block.name, block.input or {}, membership=membership, perms=perms,
                                         location_ids=location_ids)
            elif block.name in action_tools.NAMES and membership is not None:
                output = action_tools.run(block.name, block.input or {}, membership=membership, created=created)
                if (focus and block.name == "prepare_operation" and isinstance(output, dict) and output.get("action_id")
                        and str((block.input or {}).get("operation_id") or "") == "marketing_campaigns_create"):
                    from . import (
                        realtime,  # the same draft card as spoken Focus: what it says and who it reaches
                    )

                    output = realtime._campaign_draft(output, created)
            else:
                output = tools.run(block.name, block.input or {}, tenant=tenant, location_ids=location_ids,
                                   perms=perms)
                if block.name in VISUAL_TOOLS and isinstance(output, dict) and "error" not in output:
                    visuals.append({"type": block.name, "data": output})
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": json.dumps(output, ensure_ascii=False, default=str)})
        messages.append({"role": "user", "content": results})
    else:
        reply = "That took too many steps. Please ask a narrower question."
    if focus:  # cards a tool put up itself (a campaign draft, a bill's details), as in spoken Focus
        visuals += [c["visual"] for c in created if isinstance(c.get("visual"), dict)]
    navigate = next((c["navigate"] for c in created if "navigate" in c), None)
    drafts = next((c for c in created if "drafts" in c), None)
    bill = next((c["bill"] for c in created if "bill" in c), None)
    return {"reply": reply, "tools_used": used, "actions": [c for c in created if "action_id" in c],
            "navigate": navigate, "drafts": drafts, "bill": bill, "visuals": visuals[-3:]}


BRIEF_PROMPT = ("Give me my morning brief: how yesterday went compared with a normal day, anything that needs my "
                "attention today (checklists, cleaning, cash, udhaar), and the most valuable thing I could do today. "
                "Check for opportunities first.")


def brief(*, tenant, language: str = "en", location_ids=None, perms=frozenset()) -> str:
    return ask(BRIEF_PROMPT, tenant=tenant, language=language, location_ids=location_ids, feature="ai.brief",
               perms=perms)["reply"]
