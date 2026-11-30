"""Conversation history: what each person said to Vidhura and what Vidhura said back (Ask page and Focus visits).

A conversation belongs to one membership and only that person sees it. Titles come from the first question, cut
short, never from a model call.
"""

import re

from .models import Conversation, ConversationMessage

TITLE_CHARS = 60
SNIPPET_CHARS = 140
MAX_TEXT = 4000
HISTORY_MESSAGES = 12  # agent.ask keeps the last 10 of these

# English names for the cards an answer can carry (the app shows its own words where it has them).
CARD_TITLES = {
    "sales_summary": "Sales", "profit_and_loss": "Profit and loss", "stock_status": "Stock",
    "needs_attention": "Needs attention", "expenses_overview": "Expenses", "team_today": "Team today",
    "item_profit": "Profit per item", "customers_overview": "Customers", "floor_and_checklists": "Floor & checklists",
    "gst_summary": "GST", "money_check": "Cash & discounts", "loyalty_overview": "Loyalty",
    "marketing_overview": "Marketing", "audit_check": "Audit", "customer_feedback": "Feedback",
    "google_reviews": "Google reviews", "camera_checks": "Cameras", "open_proposals": "Ideas",
    "find_opportunities": "Ideas",
    # Focus mode's other cards
    "attention": "Needs attention", "action": "Action to confirm", "drafts": "Drafts to check", "order": "Order",
    "bill": "Bill",
}

_SCREEN_PREFIX = re.compile(r"^\[Screen: [^\]]{0,60}\]\s*")


def shown_question(message: str) -> str:
    """The question as the person typed it (the Ask page puts the screen's name in front for the model)."""
    return _SCREEN_PREFIX.sub("", message or "").strip()


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_LIST_MARK = re.compile(r"(^|\n)[ \t]*[-•*][ \t]+")


def flat(text: str) -> str:
    """One line of plain words: list marks and bold marks dropped (for the list's snippet)."""
    return _squash(_LIST_MARK.sub(r"\1", (text or "").replace("**", "")))


def cut(text: str, limit: int) -> str:
    """Whole words up to `limit` characters, with … when it was longer."""
    text = _squash(text)
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    space = head.rfind(" ")
    if space > limit // 2:
        head = head[:space]
    return head.rstrip(" ,.;:-") + "…"


def clean_card(card) -> dict | None:
    """Only a small summary is kept: {kind, title} (and the other kinds when an answer had several)."""
    if not isinstance(card, dict):
        return None
    kind = str(card.get("kind") or "").strip()[:40]
    if not kind:
        return None
    out = {"kind": kind, "title": _squash(str(card.get("title") or ""))[:120] or CARD_TITLES.get(kind, "")}
    kinds = card.get("kinds")
    if isinstance(kinds, list):
        more = [str(k)[:40] for k in kinds if isinstance(k, str) and k][:6]
        if len(more) > 1:
            out["kinds"] = more
    return out


def card_for_answer(result: dict) -> dict | None:
    """The card an Ask answer showed, in short: its figures first, else an action, drafts or an order."""
    visuals = [v.get("type") for v in result.get("visuals") or [] if isinstance(v, dict) and v.get("type")]
    if visuals:
        return clean_card({"kind": visuals[0], "kinds": visuals})
    actions = result.get("actions") or []
    if actions:
        first = actions[0]
        summary = first.get("summary") if isinstance(first, dict) else getattr(first, "summary", "")
        return clean_card({"kind": "action", "title": summary or "An action to confirm"})
    drafts = (result.get("drafts") or {}).get("drafts") if isinstance(result.get("drafts"), dict) else None
    if drafts:
        n = len(drafts)
        return clean_card({"kind": "drafts", "title": f"{n} draft{'s' if n != 1 else ''} to check"})
    bill = result.get("bill")
    if isinstance(bill, dict) and bill.get("lines"):
        names = ", ".join(str(line.get("name") or "") for line in bill["lines"][:3] if isinstance(line, dict))
        return clean_card({"kind": "order", "title": names or "An order for the Sell screen"})
    return None


def start(membership, *, source: str = Conversation.Source.ASK, language: str = "en", location_id=None,
          title: str = "") -> Conversation:
    return Conversation.objects.create(membership=membership, source=source, language=(language or "en")[:5],
                                       location_id=location_id, title=cut(title, TITLE_CHARS) if title else "")


def append(conversation: Conversation, messages: list[dict]) -> list[ConversationMessage | None]:
    """Add messages in order; returns what was saved, one per message given (None where one was empty and skipped).

    The first question becomes the title if there is none yet; the latest reply is the list's snippet.
    """
    rows, out = [], []
    for m in messages:
        role = m.get("role")
        text = (m.get("text") or "").strip()[:MAX_TEXT]
        card = clean_card(m.get("card"))
        if role not in ConversationMessage.Role.values or not (text or card):
            out.append(None)
            continue
        rows.append((len(out), role, text, card))
        out.append(None)
    if not rows:
        return out
    # One writer at a time per conversation, so the order numbers never collide.
    conv = Conversation.objects.select_for_update().get(id=conversation.id)
    seq = conv.message_count
    saved = ConversationMessage.objects.bulk_create([
        ConversationMessage(conversation=conv, tenant_id=conv.tenant_id, seq=seq + i, role=role, text=text, card=card)
        for i, (_, role, text, card) in enumerate(rows, start=1)
    ])
    for (position, *_), message in zip(rows, saved, strict=True):
        out[position] = message
    conv.message_count = seq + len(rows)
    replies = [(text, card) for _, role, text, card in rows if role == "assistant"]
    reply = next((flat(text) or (card or {}).get("title", "") for text, card in reversed(replies) if text), None)
    if reply is None and replies and not conv.snippet:
        reply = (replies[-1][1] or {}).get("title", "")
    if reply:
        conv.snippet = cut(reply, SNIPPET_CHARS)
    if not conv.title:
        first_question = next((text for _, role, text, _ in rows if role == "user" and text), "")
        if first_question:
            conv.title = cut(first_question, TITLE_CHARS)
    conv.save(update_fields=["message_count", "snippet", "title", "updated_at"])
    for field in ("message_count", "snippet", "title", "updated_at"):
        setattr(conversation, field, getattr(conv, field))
    return out


AUDIO_EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3"}
MAX_AUDIO_BYTES = 8_000_000


def audio_kind(f) -> str | None:
    """The voice note's type if it is one we keep (webm, ogg, mp4 or mpeg audio under 8 MB), else None."""
    kind = (getattr(f, "content_type", "") or "").split(";")[0].strip().lower()
    if kind not in AUDIO_EXT or not f.size or f.size > MAX_AUDIO_BYTES:
        return None
    return kind


def attach_audio(message: ConversationMessage, f, kind: str, seconds: float | None) -> None:
    """Keep a voice note with its message. A note sent again replaces the old one (its file goes once saved)."""
    import uuid

    from django.core.files.storage import default_storage
    from django.db import transaction

    old = message.audio.name if message.audio else ""
    message.audio.save(f"{uuid.uuid4().hex}.{AUDIO_EXT[kind]}", f, save=False)
    message.audio_seconds = round(seconds, 1) if seconds else None
    message.save(update_fields=["audio", "audio_seconds", "updated_at"])
    if old:
        transaction.on_commit(lambda: default_storage.delete(old))


def forget_audio(names: list[str]) -> None:
    """Delete voice note files once the conversation they belonged to is gone for good."""
    from django.core.files.storage import default_storage
    from django.db import transaction

    def delete():
        for name in names:
            try:
                default_storage.delete(name)
            except OSError:
                pass

    if names:
        transaction.on_commit(delete)


def recent_turns(conversation: Conversation, limit: int = HISTORY_MESSAGES) -> list[dict]:
    """The latest messages as the model's history: words only, starting with a question."""
    found = list(conversation.messages.exclude(text="").order_by("-seq")[:limit].values("role", "text"))[::-1]
    while found and found[0]["role"] != "user":
        found.pop(0)
    return found
