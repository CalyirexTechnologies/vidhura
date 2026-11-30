"""What Vidhura may bring up unasked in Focus mode, and when: like a thoughtful assistant, not a notification feed.

Every suggestion comes from the business's own records (bills left open, licences running out, approvals waiting, a
UPI QR not paid, an action never confirmed, drafts never saved, stock running out...). Each has a stable key, an
urgency (urgent, today, later), one line the voice can adapt and what would follow if the person says yes.

Rules kept here, not left to the model: nothing while the person is in the middle of something; at most one
unprompted suggestion every ten minutes; urgent only after two "not now"s in a session, or when they asked for it;
nothing at all while paused; an item dismissed (or "not today") never comes back the same day; "later" waits; what
was shown and how the person answered is remembered across reconnects and sessions.
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from django.db.models import Sum
from django.utils import timezone

from .models import AssistantPreference, SuggestionMemory

log = logging.getLogger("ai.suggestions")

RANK = {"urgent": 0, "today": 1, "later": 2}
CAP = timedelta(minutes=10)  # at most one unprompted suggestion this often
SESSION = timedelta(minutes=60)  # "in a session": answers in the last hour
LATER = timedelta(minutes=120)  # "not now" / "remind me later" waits this long by default
SHOWN_QUIET = timedelta(minutes=30)  # brought up and not answered: not again for a while
ACCEPTED_QUIET = timedelta(minutes=45)
REASONS = ("after_task", "open_question", "user_asked")
RESPONSES = ("accepted", "later", "dismissed", "not_today", "done")


def _rs(paise) -> str:
    return f"₹{(paise or 0) / 100:,.0f}"


def _scoped(qs, location_ids, field="location_id"):
    return qs if location_ids is None else qs.filter(**{f"{field}__in": location_ids})


def _item(key, urgency, say, kind, then=None) -> dict:
    return {"key": key, "urgency": urgency, "say": say, "kind": kind, "then": then}


# ---- where suggestions come from -----------------------------------------------------------------------------------

def _upi_waiting(ctx):
    from sales.models import OnlinePayment

    now = timezone.now()
    for op in OnlinePayment.objects.filter(created_by=ctx["membership"], status=OnlinePayment.Status.PENDING,
                                           created_at__gte=now - timedelta(hours=2), expires_at__gt=now,
                                           order__isnull=False).select_related("order")[:2]:
        yield _item(f"upi:{op.id}", "urgent", f"A UPI QR for {_rs(op.amount_paise)} is still waiting to be paid. "
                    "Want me to show it again or take it another way?", "payment",
                    {"tool": "collect_upi", "args": {}})


def _unfinished(ctx):
    from .models import PendingAction

    now = timezone.now()
    for a in PendingAction.objects.filter(requested_by=ctx["membership"], status=PendingAction.Status.PENDING,
                                          created_at__gte=now - timedelta(hours=6),
                                          created_at__lt=now - timedelta(minutes=10)).order_by("-created_at")[:2]:
        what = a.summary if len(a.summary) <= 70 else a.summary[:69].rsplit(" ", 1)[0] + "…"
        yield _item(f"pending_action:{a.id}", "today", f"You'd started '{what}' but didn't confirm it. Want to "
                    "finish it?", "unfinished", {"waiting_for_yes": str(a.id),
                                                 "note": "Read it back and ask 'Shall I?'; their yes is "
                                                         "confirm_action with this id."})


def _drafts(ctx):
    from .models import EntryDraft

    rows = list(EntryDraft.objects.filter(created_by=ctx["membership"], status=EntryDraft.Status.DRAFT,
                                          created_at__gte=timezone.now() - timedelta(days=3))
                .order_by("-created_at").values("batch", "title")[:30])
    batches: dict = {}
    for r in rows:
        batches.setdefault(r["batch"], []).append(r["title"])
    for batch, titles in list(batches.items())[:1]:
        n = len(titles)
        yield _item(f"drafts:{batch}", "today", f"{n} draft{'s' if n > 1 else ''} you started (like '{titles[0]}') "
                    f"{'aren' if n > 1 else 'isn'}'t saved yet. Want to look at {'them' if n > 1 else 'it'}?",
                    "unfinished", {"tool": "open_screen", "args": {"screen": "Ask Vidhura"}})


def _held_bills(ctx):
    from sales.models import Order

    if "sales.orders.view" not in ctx["perms"]:
        return
    now = timezone.now()
    old = _scoped(Order.objects.filter(status="open", created_at__lt=now - timedelta(hours=2)), ctx["location_ids"])
    n = old.count()
    if not n:
        return
    total = old.aggregate(s=Sum("total_paise"))["s"] or 0
    start = timezone.make_aware(datetime.combine(timezone.localdate(), time.min))
    when = "from yesterday or before" if not old.filter(created_at__gte=start).exists() else "from earlier"
    yield _item(f"held_bills:{timezone.localdate()}", "today",
                f"You have {n} open bill{'s' if n > 1 else ''} {when}, {_rs(total)} in all, still waiting for "
                "payment. Want to review them?", "bills",
                {"tool": "read", "args": {"operation_id": "orders_open_list"}})


def _licences(ctx):
    if not {"business.settings.view", "tasks.items.manage"} & ctx["perms"]:
        return
    from compliance.services import running_out, when_words

    today = timezone.localdate()
    for lic in running_out(ctx["location_ids"], today)[:2]:
        left = lic.days_left(today)
        yield _item(f"licence:{lic.id}:{lic.expires_on}", "urgent" if left <= 1 else "today",
                    f"Your {lic.label} {when_words(left)}. Want to note the renewal?", "licence",
                    {"tool": "open_screen", "args": {"screen": "settings"}})


def _regular_bills(ctx):
    if "money.expenses.view" not in ctx["perms"]:
        return
    from money.services import recurring_status

    today = timezone.localdate()
    for r in recurring_status(today, ctx["location_ids"]):
        if r["state"] == "overdue":
            late = (today - r["next_due"]).days
            yield _item(f"recurring:{r['id']}:{r['next_due']}", "urgent",
                        f"{r['name']} ({_rs(r['amount_paise'])}) was due {late} day{'s' if late != 1 else ''} ago. "
                        "Want to record it as paid?", "bill_due",
                        {"tool": "find_operations", "args": {"query": "pay a regular bill"}})
        elif r["state"] == "due_soon":
            yield _item(f"recurring:{r['id']}:{r['next_due']}", "later",
                        f"{r['name']} ({_rs(r['amount_paise'])}) is due on {r['next_due'].day} {r['next_due']:%b}.",
                        "bill_due", None)


def _suppliers(ctx):
    if "inventory.stock.view" not in ctx["perms"]:
        return
    from inventory.services import supplier_balances

    for s in supplier_balances()[:2]:
        if s["overdue_days"] > 0:
            yield _item(f"supplier:{s['id']}:{timezone.localdate()}", "today",
                        f"{s['name']} is owed {_rs(s['balance_paise'])}, due {s['overdue_days']} day"
                        f"{'s' if s['overdue_days'] != 1 else ''} ago. Want to record a payment?", "supplier_due",
                        {"tool": "find_operations", "args": {"query": "pay a supplier"}})


def _approvals(ctx):
    today = timezone.localdate()
    perms = ctx["perms"]
    if "people.leave.approve" in perms:
        from people.models import LeaveRequest

        n = LeaveRequest.objects.filter(status="requested").count()
        if n:
            yield _item(f"leave:{today}", "today", f"{n} leave request{'s are' if n > 1 else ' is'} waiting for you. "
                        "Want to go through them?", "approval",
                        {"tool": "read", "args": {"operation_id": "people_leave_list"}})
    if "money.expenses.approve" in perms:
        from money.models import Expense

        claims = _scoped(Expense.objects.filter(status="pending"), ctx["location_ids"])
        n = claims.count()
        if n:
            total = claims.aggregate(s=Sum("amount_paise"))["s"] or 0
            yield _item(f"claims:{today}", "today", f"{n} expense claim{'s' if n > 1 else ''} ({_rs(total)}) "
                        f"{'are' if n > 1 else 'is'} waiting for approval. Want to look?", "approval",
                        {"tool": "read", "args": {"operation_id": "money_expenses_list"}})
    if "sales.refund.approve" in perms:
        from sales.models import Refund

        n = _scoped(Refund.objects.filter(status="requested"), ctx["location_ids"], "order__location_id").count()
        if n:
            yield _item(f"refunds:{today}", "today", f"{n} refund{'s are' if n > 1 else ' is'} waiting for your OK. "
                        "Want to see?", "approval", {"tool": "open_screen", "args": {"screen": "orders"}})


def _stock(ctx):
    if "inventory.stock.view" not in ctx["perms"]:
        return
    from inventory.services import levels

    rows = levels(ctx["location_ids"])
    today = timezone.localdate()
    out = [r["name"] for r in rows if r["state"] == "out"]
    low = [r["name"] for r in rows if r["state"] == "low"]
    if out:
        yield _item(f"stock_out:{today}", "urgent", f"{', '.join(out[:3])} {'are' if len(out) > 1 else 'is'} out of "
                    "stock. Want me to draft the order?", "stock", {"tool": "draft_purchase_order", "args": {}})
    if low:
        yield _item(f"stock_low:{today}", "today", f"{', '.join(low[:3])} {'are' if len(low) > 1 else 'is'} running "
                    "low. Want me to draft the order?", "stock", {"tool": "draft_purchase_order", "args": {}})


def _tasks(ctx):
    if not {"tasks.items.view", "tasks.items.view_own"} & ctx["perms"]:
        return
    from tasks.models import Task

    today = timezone.localdate()
    old = (_scoped(Task.objects.filter(status="open", run_date__lt=today - timedelta(days=1))
                   .exclude(kind__in=["cleanup", "system"]), ctx["location_ids"]).order_by("run_date"))
    t = old.first()
    if t is not None:
        days = (today - t.run_date).days
        yield _item(f"task:{t.id}", "later", f"'{t.title}' has been open for {days} days. Want to mark it done or "
                    "drop it?", "task", {"tool": "find_operations", "args": {"query": "complete a task"}})


def _messages(ctx):
    if "customers.records.view" not in ctx["perms"]:
        return
    from messaging.models import CustomerMessage

    since = timezone.now() - timedelta(days=2)
    m = (CustomerMessage.objects.filter(status__in=["failed", "held"], created_at__gte=since)
         .select_related("customer").order_by("-created_at").first())
    if m is not None:
        who = m.customer.name or "a customer"
        yield _item(f"message:{m.id}", "today", f"Your {m.get_channel_display()} message to {who} didn't go "
                    f"({'held back' if m.status == 'held' else 'it failed'}). Want to try again?", "message",
                    {"tool": "workflow_start", "args": {"goal": f"message {who}", "kind": "message"}})


def _staff(ctx):
    if "people.attendance.view" not in ctx["perms"]:
        return
    from people.services import day_board

    today = timezone.localdate()
    not_in = [p["name"] for p in day_board(today, ctx["location_ids"]) if p["status"] == "not_in"]
    if not_in:
        yield _item(f"not_in:{today}", "urgent", f"{', '.join(not_in[:3])} {'are' if len(not_in) > 1 else 'is'}n't "
                    "in yet and the shift has started. Want to see today's attendance?", "staff",
                    {"tool": "team_today", "args": {}})


def _proposals(ctx):
    if "ai.proposals.view" not in ctx["perms"]:
        return
    from .models import Proposal

    p = Proposal.objects.filter(status="open").order_by("-impact_paise").first()
    if p is not None:
        yield _item(f"proposal:{p.id}", "later", f"I have an idea that could add about {_rs(p.impact_paise)} a month: "
                    f"{p.title}. Want to hear it?", "idea", {"tool": "open_proposals", "args": {}})


SOURCES = (_upi_waiting, _unfinished, _staff, _licences, _regular_bills, _stock, _held_bills, _approvals, _drafts,
           _suppliers, _messages, _tasks, _proposals)


def collect(membership, perms=frozenset(), location_ids=None) -> list[dict]:
    """Everything worth bringing up now, most urgent first. A source that fails is skipped, never the whole list."""
    ctx = {"membership": membership, "perms": set(perms), "location_ids": location_ids}
    out: list[dict] = []
    for source in SOURCES:
        try:
            out.extend(source(ctx) or [])
        except Exception:  # noqa: BLE001 - one broken source must not silence the rest
            log.exception("suggestion source %s failed", source.__name__)
    return sorted(out, key=lambda i: RANK[i["urgency"]])


# ---- memory and preferences ----------------------------------------------------------------------------------------

def prefs(membership) -> AssistantPreference:
    p = AssistantPreference.objects.filter(membership=membership).first()
    if p is None:
        p = AssistantPreference.objects.create(membership=membership)
    if p.suggestions != "normal" and p.until and p.until <= timezone.now():
        p.suggestions, p.until = "normal", None
        p.save(update_fields=["suggestions", "until", "updated_at"])
    return p


def _session_noes(membership) -> int:
    return SuggestionMemory.objects.filter(membership=membership, state__in=["later", "dismissed", "not_today"],
                                           answered_at__gte=timezone.now() - SESSION).count()


def _quiet(m: SuggestionMemory | None, now, today) -> str:
    """Why an item must not be brought up again now ('' when it may)."""
    if m is None:
        return ""
    if m.hidden_on == today:
        return {"done": "done", "not_today": "not_today"}.get(m.state, "dismissed")
    if m.snoozed_until and m.snoozed_until > now:
        return "later"
    if m.state == "accepted" and m.answered_at and m.answered_at > now - ACCEPTED_QUIET:
        return "accepted"
    if m.state == "shown" and m.shown_at and m.shown_at > now - SHOWN_QUIET:
        return "shown"
    return ""


def _remember_shown(membership, keys: list[str], now) -> None:
    for key in keys:
        m, _ = SuggestionMemory.objects.get_or_create(membership=membership, key=key[:120])
        m.state, m.shown_at, m.times_shown = "shown", now, m.times_shown + 1
        m.snoozed_until = None
        m.save(update_fields=["state", "shown_at", "times_shown", "snoozed_until", "updated_at"])


def _public(item: dict) -> dict:
    return {k: item[k] for k in ("key", "urgency", "say", "then") if item.get(k) is not None}


def next_suggestion(membership, perms=frozenset(), location_ids=None, *, busy: bool = False,
                    reason: str = "after_task") -> dict:
    """At most one thing to bring up now (or a short list when the person asked what's pending)."""
    from . import workflow

    now, today = timezone.now(), timezone.localdate()
    reason = reason if reason in REASONS else "after_task"
    p = prefs(membership)
    items = collect(membership, perms, location_ids)
    memory = {m.key: m for m in SuggestionMemory.objects.filter(membership=membership,
                                                                key__in=[i["key"] for i in items])}
    if reason == "user_asked":
        # They asked: tell them everything that is really pending (accuracy first), saying what they put off.
        listed = []
        for it in items[:6]:
            row = _public(it)
            said = _quiet(memory.get(it["key"]), now, today)
            if said in ("later", "not_today", "dismissed"):
                row["you_said"] = said
            if said == "done":
                continue
            listed.append(row)
        _remember_shown(membership, [r["key"] for r in listed if "you_said" not in r], now)
        return {"items": listed, "count": len(listed),
                "how": "They asked, so name the two or three most urgent in a short sentence each (urgent first, even "
                       "if they asked for urgent-only reminders) and offer to start one. Items marked you_said were "
                       "put off: mention them briefly last, if at all."
                       if listed else "Nothing is pending: say so in a few words."}
    server_busy = workflow.busy(membership)
    if busy or server_busy["busy"]:
        return {"suggestion": None, "why": "busy",
                "note": "The person is in the middle of something (" + (server_busy.get("why") or "a job on the "
                        "screen") + "). Bring nothing else up; finish the current job first."}
    unprompted = reason == "after_task"
    if unprompted and p.suggestions == "off":
        return {"suggestion": None, "why": "paused", "note": "They asked for no suggestions for now. Say nothing extra."}
    if unprompted and p.last_offered_at and now - p.last_offered_at < CAP:
        return {"suggestion": None, "why": "too_soon", "note": "Something was brought up a few minutes ago. Say "
                                                               "nothing extra."}
    urgent_only = p.suggestions == "urgent_only" or (unprompted and _session_noes(membership) >= 2)
    for it in items:
        if _quiet(memory.get(it["key"]), now, today):
            continue
        if urgent_only and it["urgency"] != "urgent":
            continue
        _remember_shown(membership, [it["key"]], now)
        p.last_offered_at = now
        p.save(update_fields=["last_offered_at", "updated_at"])
        return {"suggestion": _public(it),
                "how": "Say it in one short sentence starting 'By the way' or 'One more thing', end with its one "
                       "question, then stop and listen. Record their answer with suggestion_response."}
    return {"suggestion": None, "why": "nothing", "note": "Nothing worth bringing up. Say nothing extra."}


# Actions whose yes ends a job (a bill sent, a record saved). A bill made or paid goes on to the next step instead.
TERMINAL_KINDS = {"send_bill", "add_task", "sold_out", "table_status", "apply_proposal", "draft_po"}


def after_tool(name: str, out: dict, membership, perms=frozenset(), location_ids=None) -> None:
    """A job just finished (sent, saved, or turned down): the one thing worth bringing up now, if any, rides on the
    result, so the voice can add it at this natural break. Every rule of next_suggestion applies (never mid-job)."""
    if name not in ("confirm_action", "cancel_action") or not isinstance(out, dict):
        return
    try:
        from . import workflow

        job = workflow.active(membership)
        if job is not None and job.status == "active":
            # The job under way sees this yes or no now, even if the voice didn't report it; when the result has no
            # next step of its own (or it failed), the job's next step rides on it so the voice goes straight on.
            view = workflow.advance(job)
            result = out.get("output")
            acted = (out.get("actions") or [None])[0]
            ours = acted is not None and acted.created_at >= job.created_at - timedelta(seconds=30)
            if isinstance(result, dict) and ours and job.status == "active" and (
                    "error" in result or "next" not in result):
                result["workflow_next"] = view["next"]
    except Exception:  # noqa: BLE001 - bookkeeping must never spoil the result
        log.exception("workflow refresh after %s failed", name)
    output, actions = out.get("output"), out.get("actions") or []
    if not isinstance(output, dict) or output.get("status") not in ("done", "cancelled") or not actions:
        return
    action = actions[0]
    op = str((getattr(action, "params", None) or {}).get("operation_id") or "")
    if output["status"] == "done" and not (getattr(action, "kind", "") in TERMINAL_KINDS or (
            getattr(action, "kind", "") == "api_operation" and not op.startswith("orders_"))):
        return
    try:
        from . import bills

        if output["status"] == "cancelled":
            from sales.models import Order

            about = bills.order_of(action)
            if about and Order.objects.filter(id=about, status="open").exists():
                return  # a change or payment for an open bill was turned down: that bill is still being worked on
        got = next_suggestion(membership, perms, location_ids, reason="after_task")
    except Exception:  # noqa: BLE001 - a reminder must never spoil the result it rides on
        log.exception("suggestion after %s failed", name)
        return
    if got.get("suggestion"):
        say = got["suggestion"]["say"]
        output["by_the_way"] = {**got["suggestion"], "how": (
            "First say what happened. Then add this as one more sentence starting 'By the way' or 'One more thing', "
            "with its one question, and stop. Record their answer with suggestion_response.")}
        first = say.split(" ", 1)[0]
        output["then_say"] = "By the way, " + (say[:1].lower() + say[1:] if first in ("You", "Your", "You'd") else say)
        output["note"] = ((output.get("note") or "") + " Say what happened in a few words, then add as one more "
                          f"sentence: \"{output['then_say']}\" and stop.").strip()


def respond(membership, key: str, response: str, minutes: int | None = None) -> dict:
    key = str(key or "").strip()[:120]
    if not key:
        return {"error": "Which suggestion? Pass its key."}
    if response not in RESPONSES:
        return {"error": f"response is one of {', '.join(RESPONSES)}."}
    now, today = timezone.now(), timezone.localdate()
    m, _ = SuggestionMemory.objects.get_or_create(membership=membership, key=key)
    m.state, m.answered_at = response, now
    m.snoozed_until = now + (timedelta(minutes=max(5, min(int(minutes), 24 * 60))) if minutes else LATER) \
        if response == "later" else None
    m.hidden_on = today if response in ("dismissed", "not_today", "done") else None
    m.save()
    say = {"accepted": "Go ahead with it now (any change still asks 'Shall I?' first).",
           "later": "Say 'Sure, we can come back to that later.' and move on.",
           "dismissed": "Say 'Okay.' in a word or two and move on. It won't come up again today.",
           "not_today": "Say 'Okay, not today.' and move on. It won't come up again today.",
           "done": "Say 'Great.' and move on."}[response]
    return {"ok": True, "key": key, "state": response, "note": say}


def set_preferences(membership, mode: str, minutes: int | None = None) -> dict:
    p = prefs(membership)
    now = timezone.now()
    end_of_day = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time.min))
    if mode == "normal":
        p.suggestions, p.until = "normal", None
        note = "Say you'll mention things again when they come up."
    elif mode == "urgent_only":
        p.suggestions = "urgent_only"
        p.until = now + timedelta(minutes=int(minutes)) if minutes else end_of_day
        note = "Say you'll only bring up urgent things."
    elif mode == "pause":
        p.suggestions = "off"
        p.until = now + timedelta(minutes=max(5, min(int(minutes), 24 * 60))) if minutes else now + timedelta(hours=2)
        note = "Say you'll hold off on suggestions; they can still ask what's pending any time."
    else:
        return {"error": "mode is normal, urgent_only or pause."}
    p.save(update_fields=["suggestions", "until", "updated_at"])
    return {"ok": True, "mode": p.suggestions, "until": timezone.localtime(p.until).strftime("%H:%M") if p.until
            else None, "note": note}


# ---- the tools -----------------------------------------------------------------------------------------------------

TOOLS = [
    {"name": "suggestions_next",
     "description": "One thing worth bringing up that the person didn't ask about (a bill left unpaid, a licence "
                    "running out, approvals waiting, stock running out...), or none. Only at a natural break: "
                    "after_task (a job just finished), open_question ('anything else?', 'what's happening?'), or "
                    "user_asked ('what's pending?', 'what needs me?': returns a short list). It applies the "
                    "person's preferences and never interrupts a job.",
     "input_schema": {"type": "object", "properties": {
         "reason": {"type": "string", "enum": list(REASONS)},
         "busy": {"type": "boolean", "description": "true if anything still waits for their yes, a QR is up or a "
                                                    "job is under way"}}, "required": ["reason"]}},
    {"name": "suggestion_response",
     "description": "How the person answered a suggestion: accepted (yes), later ('not now', 'remind me later'), "
                    "not_today ('don't ask me about this again today'), dismissed ('no', 'leave it'), done ('already "
                    "did it').",
     "input_schema": {"type": "object", "properties": {
         "key": {"type": "string", "description": "The suggestion's key"},
         "response": {"type": "string", "enum": list(RESPONSES)},
         "minutes": {"type": "integer", "description": "For later: how long to wait, if they said"}},
         "required": ["key", "response"]}},
    {"name": "suggestion_preferences",
     "description": "How much to bring up unasked: urgent_only ('only mention urgent things'), pause ('stop "
                    "suggesting things for now'), normal ('you can suggest things again').",
     "input_schema": {"type": "object", "properties": {
         "mode": {"type": "string", "enum": ["normal", "urgent_only", "pause"]},
         "minutes": {"type": "integer", "description": "For how long, if they said"}}, "required": ["mode"]}},
]
NAMES = {t["name"] for t in TOOLS}


def run(name: str, args: dict, *, membership, perms=frozenset(), location_ids=None) -> dict:
    args = args or {}
    if name == "suggestions_next":
        return next_suggestion(membership, perms, location_ids, busy=bool(args.get("busy") or args.get("_focus_busy")),
                               reason=str(args.get("reason") or "after_task"))
    if name == "suggestion_response":
        return respond(membership, str(args.get("key") or ""), str(args.get("response") or ""), args.get("minutes"))
    if name == "suggestion_preferences":
        return set_preferences(membership, str(args.get("mode") or ""), args.get("minutes"))
    return {"error": f"Unknown tool {name}"}


INSTRUCTIONS = (
    "\n\nLike a thoughtful assistant, not a notification feed. You may bring up ONE thing they didn't ask about, "
    "only at a natural break: right after a job finished (a bill paid and sent, or turned down; a record saved) "
    "call suggestions_next with reason after_task; when they ask something open ('anything else?') use "
    "open_question. Never mid-job (a 'Shall I?' waiting, a bill or QR open, a message being prepared): finish that "
    "first. Never as your first words, never twice in a row. When a confirm_action or cancel_action result carries "
    "by_the_way (the job just ended), say what happened and then its then_say, as one more sentence, and stop; "
    "don't call suggestions_next again for that break. If it returns a suggestion, say it in one sentence "
    "starting 'By the way' or 'One more thing', with its one question, then stop. If none, add nothing. Record the "
    "answer with suggestion_response: yes → accepted, then do it (changes still ask 'Shall I?'); 'not now' or "
    "'later' → later, and say 'Sure, we can come back to that later.'; 'don't ask me about this again today' → "
    "not_today; 'no' or 'leave it' → dismissed; 'already done' → done. Then move on and never raise it again unless "
    "asked. 'Only mention urgent things' → suggestion_preferences urgent_only; 'stop suggesting things for now' → "
    "pause; 'you can suggest again' → normal; acknowledge in a few words. 'What's pending?' or 'what needs me?' → "
    "suggestions_next with reason user_asked, then the two or three most urgent in a sentence each. 'What's "
    "happening today?' → a short overview (sales so far from sales_summary, and how many things need them from "
    "suggestions_next user_asked) in two sentences, then offer the details. 'Just tell me about X' → only X, with no "
    "reminder after it. There is no calendar or meetings in Vidhura: if asked about meetings, say plainly that no "
    "calendar is connected and offer the business day instead. Small talk ('how are you?', 'thanks', 'good "
    "morning') gets a short warm reply in kind (for example 'I'm good, thanks for asking!'), with no task, figure "
    "or reminder pushed: this replaces the rule above about offering something useful after a greeting. Anything "
    "off the work (jokes, songs, poems, stories, games, politics) is still declined in one friendly line.")
