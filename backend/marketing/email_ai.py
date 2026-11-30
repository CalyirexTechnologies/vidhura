"""An email campaign from one sentence ("Send a Diwali offer to my existing customers"): who it should go to, and an AI
draft of the subject and body that uses the business's real services and prices only.

Choosing the group is plain rules over the sentence (no AI), so it is predictable; when the sentence doesn't say,
`confident` is false and the screen or Vidhura asks "Who should get it?". The AI (ai.llm: Claude on Bedrock with the
OpenAI backup, metered there) writes only the words; every ₹ amount and % it writes is checked against the menu and
the objective, and anything else comes back as a warning to fix before approving. Nothing is saved or sent here.
"""

from __future__ import annotations

import re

from django.conf import settings
from rest_framework.exceptions import ValidationError

from .emailing import audience_label, resolve

DRAFT_TOOL = {
    "name": "email_draft",
    "description": "Return the email.",
    "input_schema": {"type": "object", "properties": {
        "subject": {"type": "string", "description": "Under 60 characters; may use {name}"},
        "body": {"type": "string", "description": "Starts 'Hi {name},', 2-4 short paragraphs, signed with the business name"},
    }, "required": ["subject", "body"]},
}

SEGMENT_WORDS = [
    (r"\b(haven'?t|have not|not|no|didn'?t)\b.{0,30}\b(bought|purchased|visited|come|came|ordered|been)\b", "lapsed_days"),
    (r"\b(lapsed|inactive|lost|win.?back|dormant)\b", "lapsed_days"),
    (r"\b(existing|current|past|old|previous|all( of)?( my)?)\s+(customers|clients|guests)\b", "existing_customers"),
    (r"\bmy customers\b", "existing_customers"),
    (r"\b(subscribers|newsletter|email list|mailing list|signed up)\b", "subscribers"),
    (r"\b(regulars?|loyal)\b", "regular"),
    (r"\bnew customers\b", "new"),
    (r"\bbirthdays?\b", "birthday"),
    (r"\b(big spenders|top customers|best customers|vip)\b", "big_spenders"),
]


def menu(limit: int = 30) -> list[dict]:
    """The business's real services and products with their prices (open-price ones have none to quote)."""
    from catalog.models import Item

    return [{"id": str(i.id), "name": i.name, "kind": i.kind,
             "price_paise": None if i.is_open_price else i.price_paise}
            for i in Item.objects.filter(is_active=True, is_combo=False).order_by("position", "name")[:limit]]


def guess_audience(objective: str, items: list[dict]) -> dict:
    """The group the sentence asks for, by rules. 'confident' is False when it doesn't say."""
    text = (objective or "").lower()
    focus = next((i for i in sorted(items, key=lambda i: -len(i["name"])) if i["name"].lower() in text), None)
    for pattern, key in SEGMENT_WORDS:
        if re.search(pattern, text):
            params = {}
            if key == "lapsed_days":
                m = re.search(r"(\d{1,3})\s*(days?|d\b)", text)
                months = re.search(r"(\d{1,2})\s*months?", text)
                params["days"] = int(m.group(1)) if m else int(months.group(1)) * 30 if months else 90
            return {"key": key, "params": params, "confident": True, "focus_item": focus}
    return {"key": "existing_customers", "params": {}, "confident": False, "focus_item": focus}


def _rupees(paise) -> str:
    return f"₹{paise / 100:,.0f}" if paise % 100 == 0 else f"₹{paise / 100:,.2f}"


def check_numbers(text: str, items: list[dict], objective: str, offer) -> list[str]:
    """Every ₹ amount and % in the draft must come from the menu, the offer or the owner's own words."""
    prices = {round(i["price_paise"] / 100, 2) for i in items if i["price_paise"]}
    allowed_pct = {int(p) for p in re.findall(r"(\d{1,2})\s*%", objective or "")}
    allowed_rs = {float(x.replace(",", "")) for x in re.findall(r"(?:₹|rs\.?|inr)\s?([\d,]+(?:\.\d+)?)",
                                                                (objective or "").lower())}
    if offer is not None:
        if offer.kind == "percent":
            allowed_pct.add(offer.value)
        else:
            allowed_rs.add(round(offer.value / 100, 2))
        if offer.min_bill_paise:
            allowed_rs.add(round(offer.min_bill_paise / 100, 2))
    warnings = []
    for raw in re.findall(r"(?:₹|Rs\.?|INR)\s?([\d,]+(?:\.\d+)?)", text, flags=re.IGNORECASE):
        value = float(raw.replace(",", ""))
        if value not in prices and value not in allowed_rs:
            warnings.append(f"The draft mentions ₹{raw}, which isn't a price on your menu or in your offer. Check it.")
    for raw in re.findall(r"(\d{1,3})\s*%", text):
        if int(raw) not in allowed_pct:
            warnings.append(f"The draft mentions {raw}%, which you didn't ask for. Check it.")
    return list(dict.fromkeys(warnings))


def draft(*, objective: str, audience_key: str = "", params: dict | None = None, offer=None, item_id: str = "",
          language: str = "en", tenant=None) -> dict:
    """The group (with who was left out and why) and an AI draft of the subject and body. Nothing is saved."""
    from ai import llm
    from tenancy.templates import TEMPLATES

    from .studio import LANG_NAMES

    objective = (objective or "").strip()[:300]
    if not objective:
        raise ValidationError({"objective": "Say what the email is for, e.g. a Diwali offer for existing customers."})
    items = menu()
    guess = guess_audience(objective, items)
    key = audience_key or guess["key"]
    params = params if params is not None else (guess["params"] if not audience_key or audience_key == guess["key"]
                                                else {})
    focus = next((i for i in items if i["id"] == item_id), None) if item_id else guess["focus_item"]
    if key == "service" and not params.get("item") and focus:
        params = {**params, "item": focus["id"]}
    group = resolve(key, params)
    template = TEMPLATES.get(getattr(tenant, "template", ""), None)
    listing = "\n".join(f"- {i['name']}" + (f": {_rupees(i['price_paise'])}" if i["price_paise"] else "")
                        for i in ([focus] if focus else []) + [i for i in items if i is not focus][:24])
    offer_text = ""
    if offer is not None:
        value = f"{offer.value}% off" if offer.kind == "percent" else f"{_rupees(offer.value)} off"
        offer_text = (f"Offer code {offer.code}: {value}"
                      + (f" on bills of {_rupees(offer.min_bill_paise)} or more" if offer.min_bill_paise else "")
                      + (f", valid till {offer.valid_until:%d %b}" if offer.valid_until else ""))
    prompt = (f"Business: {getattr(tenant, 'name', '')} ({template.label if template else 'a small business'}) in India.\n"
              f"What the owner wants: {objective}\n"
              f"Who gets it: {audience_label(key, params)}\n"
              + (f"Focus on: {focus['name']}\n" if focus else "")
              + (offer_text + "\n" if offer_text else "")
              + f"Their real services and products (use only these names and prices):\n{listing or '- (none listed)'}\n"
              f"Write one email in {LANG_NAMES.get(language, 'English')} to customers who said yes to offers. "
              "Subject under 60 characters (may use {name}). Body starts 'Hi {name},' (keep {name} exactly), 2-4 short "
              "paragraphs, one clear reason to come, and signs off with the business name. Mention a price only "
              "exactly as listed, and a discount only if the owner or the offer gives one. No invented dates, "
              "claims, prices or links. No emoji, no hashtags. Don't add an unsubscribe line (it is added for you).")
    message = llm.create(feature="ai.chat", model=settings.AI["FAST_MODEL"], max_tokens=900, tools=[DRAFT_TOOL],
                         system="You write honest, specific marketing emails for small Indian businesses. Never "
                                "invent prices, offers or facts.",
                         messages=[{"role": "user", "content": prompt}])
    out = None
    for block in message.content:
        if getattr(block, "type", "") == "tool_use":
            out = block.input or {}
            break
    if not out or not out.get("body"):
        raise ValidationError({"detail": "Couldn't write the email just now. Try again."})
    subject, body = str(out.get("subject", ""))[:150], str(out["body"])[:1000]
    return {"objective": objective, "subject": subject, "message": body,
            "audience": {"key": key, "params": group["params"], "label": group["label"],
                         "confident": bool(audience_key) or guess["confident"], "eligible": group["eligible"],
                         "matched": group["matched"], "no_email": group["no_email"], "no_consent": group["no_consent"],
                         "unsubscribed": group["unsubscribed"], "suppressed": group["suppressed"]},
            "focus_item": {"id": focus["id"], "name": focus["name"]} if focus else None,
            "offer": {"id": str(offer.id), "code": offer.code} if offer is not None else None,
            "warnings": check_numbers(f"{subject}\n{body}", items, objective, offer)}
