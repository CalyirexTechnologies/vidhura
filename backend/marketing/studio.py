"""Marketing studio: who to message, AI-written messages and captions, AI images, influencers, and what it all earned.

WhatsApp goes only to customers who said yes. Images are made with OpenAI (the user's credits) and kept as public
media (they are meant to be posted). Every paid call is metered; campaign and influencer spend lands in Expenses.
"""

import base64
import json
import logging
import urllib.error
import urllib.request
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record
from metering import credits
from metering.services import record_cost

log = logging.getLogger(__name__)

AUDIENCES = {
    "all": "Everyone who said yes to offers",
    "regular": "Regulars (8+ visits)",
    "occasional": "Occasional visitors",
    "new": "New customers",
    "slipping": "Slipping away (no visit in 30+ days)",
    "lapsed": "Lapsed (no visit in 60+ days)",
    "birthday": "Birthdays this week",
    "big_spenders": "Top 20% by spend",
    "loyalty": "Loyalty members with points",
}


def audience(key: str):
    """Opted-in customers in a segment."""
    from customers.models import Customer
    from customers.services import segment

    if key not in AUDIENCES:
        raise ValidationError({"audience": "Pick an audience from the list."})
    people = list(Customer.objects.filter(marketing_opt_in=True))
    today = timezone.localdate()
    if key == "all":
        return people
    if key == "birthday":
        week = {(today + timedelta(days=d)).timetuple()[1:3] for d in range(7)}
        return [c for c in people if c.birthday_month and (c.birthday_month, c.birthday_day) in week]
    if key == "big_spenders":
        ranked = sorted(people, key=lambda c: -c.spend_paise)
        return ranked[: max(1, len(ranked) // 5)] if ranked else []
    if key == "loyalty":
        from loyalty.models import Entry

        with_points = {r["customer_id"] for r in Entry.objects.values("customer_id").annotate(p=Sum("points"))
                       .filter(p__gt=0)}
        return [c for c in people if c.id in with_points]
    return [c for c in people if segment(c, today) == key]


def audiences() -> list[dict]:
    from customers.models import Customer

    total = Customer.objects.count()
    opted = Customer.objects.filter(marketing_opt_in=True).count()
    return [{"key": k, "label": label, "count": len(audience(k)), "customers": total, "opted_in": opted}
            for k, label in AUDIENCES.items()]


def message_price_paise() -> int:
    from metering import pricebook

    p = pricebook.lookup("msg91", "whatsapp.marketing")
    return int(p.per_unit_micros.get("messages", 0) / 10_000) if p else 0


def estimate_paise(channel: str, recipients: int) -> int:
    """What sending a campaign to this many people costs: WhatsApp at the provider's price per message (what a sent
    campaign books as a marketing expense), email at its credits."""
    if recipients <= 0:
        return 0
    if channel == "email":
        from metering import credits

        return credits.value_paise(credits.credits_for("email.marketing", {"messages": recipients}))
    return recipients * message_price_paise()


def campaign_budget(channel: str, recipients: int) -> dict:
    """The marketing budget with this campaign's estimated cost: spent, left, left after, and a sentence."""
    from money.services import budget_status

    est = estimate_paise(channel, recipients)
    return {**budget_status("marketing", planned_paise=est), "estimate_paise": est}


COMEBACK_DAYS = 14


def campaign_results(campaign) -> dict:
    """What a sent campaign did. Only the people who got the message count: how many came back within 14 days (or
    until the offer ended, up to 30), their bills, and what they spent. Bills where someone else used the code
    (it was shared) are counted apart. The cost is the messages plus the discount the code gave."""
    from datetime import datetime, time

    from sales.models import Order

    from .models import CampaignRecipient

    cost = campaign.sent_count * message_price_paise() if campaign.channel != "email" else 0
    out = {"visits": 0, "came_back": 0, "came_back_pct": None, "bills": 0, "revenue_paise": 0, "used_code": 0,
           "discount_paise": 0, "cost_paise": cost, "total_cost_paise": cost, "others_used_code": 0,
           "others_revenue_paise": 0, "return_x": None, "conversion_pct": None, "window_days": COMEBACK_DAYS,
           "counting_until": None, "still_counting": False}
    if not campaign.sent_at:
        return out
    until = campaign.sent_at + timedelta(days=COMEBACK_DAYS)
    offer = campaign.offer
    if offer and offer.valid_until:
        offer_end = timezone.make_aware(datetime.combine(offer.valid_until, time.max), timezone.get_current_timezone())
        until = min(max(until, offer_end), campaign.sent_at + timedelta(days=30))
    window = Order.objects.filter(status=Order.Status.PAID, paid_at__gte=campaign.sent_at, paid_at__lt=until)
    people = campaign.recipients.filter(status=CampaignRecipient.Status.SENT).values("customer_id")
    theirs = window.filter(customer_id__in=people)
    agg = theirs.aggregate(bills=Count("id"), people=Count("customer_id", distinct=True), revenue=Sum("total_paise"))
    came = agg["people"] or 0
    revenue = agg["revenue"] or 0
    if offer:
        coded = theirs.filter(offer=offer).aggregate(n=Count("id"), off=Sum("discount_paise"))
        others = window.filter(offer=offer).exclude(customer_id__in=people).aggregate(n=Count("id"),
                                                                                       s=Sum("total_paise"))
        out.update(used_code=coded["n"] or 0, discount_paise=coded["off"] or 0, others_used_code=others["n"] or 0,
                   others_revenue_paise=others["s"] or 0)
    total_cost = cost + out["discount_paise"]
    pct = round(came * 100 / campaign.sent_count, 1) if campaign.sent_count else None
    out.update(visits=came, came_back=came, came_back_pct=pct, conversion_pct=pct, bills=agg["bills"] or 0,
               revenue_paise=revenue, total_cost_paise=total_cost,
               # A multiplier on a few paise means nothing: only show a return once the spend is ₹100 or more.
               return_x=round(revenue / total_cost, 1) if total_cost >= 10000 else None,
               counting_until=until, still_counting=timezone.now() < until)
    return out


def campaign_expense(campaign, membership) -> None:
    """What a sent campaign cost goes into Expenses (marketing), once."""
    from messaging.service import is_dev
    from money.models import Expense, ExpenseCategory
    from tenancy.models import Location

    if is_dev():
        return  # nothing was really sent, so nothing was spent
    cost = campaign.sent_count * message_price_paise()
    category = ExpenseCategory.objects.filter(main="marketing", is_active=True).first()
    location = Location.objects.filter(is_active=True).order_by("created_at").first()
    if cost <= 0 or category is None or location is None or Expense.objects.filter(
            source=Expense.Source.CAMPAIGN, source_ref=str(campaign.id)).exclude(status="void").exists():
        return
    Expense.objects.create(location=location, category=category, spent_on=timezone.localdate(), amount_paise=cost,
                           vendor="WhatsApp (MSG91)", paid_by=Expense.PaidBy.UPI, status=Expense.Status.APPROVED,
                           note=f"Campaign: {campaign.name} ({campaign.sent_count} messages)", created_by=membership,
                           decided_by=membership, decided_at=timezone.now(), source=Expense.Source.CAMPAIGN,
                           source_ref=str(campaign.id))


# ---- AI writing ---------------------------------------------------------------------------------------------------------

WRITE_TOOL = {
    "name": "drafts",
    "description": "Return the drafts.",
    "input_schema": {"type": "object", "properties": {"options": {"type": "array", "items": {"type": "object", "properties": {
        "text": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}},
        "image_idea": {"type": "string", "description": "For social posts: a photo description for an image model"},
        "subject": {"type": "string", "description": "For email: the subject line"}},
        "required": ["text"]}}}, "required": ["options"]},
}

LANG_NAMES = {"en": "English", "hi": "Hindi", "kn": "Kannada", "te": "Telugu", "ta": "Tamil", "ml": "Malayalam",
              "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati"}


def write(*, goal: str, channel: str, audience_key: str = "", offer=None, language: str = "en", tenant=None) -> list[dict]:
    """Three short drafts for WhatsApp, Instagram or SMS, in the business's own voice."""
    from ai import llm
    from tenancy.templates import TEMPLATES

    template = TEMPLATES.get(getattr(tenant, "template", ""), None)
    offer_text = ""
    if offer is not None:
        value = f"{offer.value}% off" if offer.kind == "percent" else f"₹{offer.value / 100:,.0f} off"
        offer_text = f"Offer: {value} with code {offer.code}" + (f", till {offer.valid_until:%d %b}" if offer.valid_until else "")
    rules = {
        "whatsapp": "WhatsApp message to a customer who opted in: under 320 characters, warm and personal, start "
                    "with 'Hi {name},' (keep {name} exactly), one clear reason to visit, the offer code if any, and "
                    "end with the business name. No hashtags. At most one emoji.",
        "instagram": "Instagram caption: 2-4 short lines, inviting, local and specific, with 5-8 relevant hashtags in "
                     "'hashtags' (without #), and an 'image_idea' describing an appetising, realistic photo to go with it.",
        "sms": "SMS: under 160 characters, plain words, the offer code if any, the business name at the end.",
        "email": "Email to a customer who signed up: put a short subject (under 60 characters, may use {name}) in 'subject', and the body in 'text': start with 'Hi {name},' (keep {name} exactly), 2-4 short paragraphs, one clear reason to visit, the offer code if any, and sign off with the business name. No hashtags, no emoji.",
    }
    if channel not in rules:
        raise ValidationError({"channel": "Pick WhatsApp, Instagram, SMS or email."})
    from .email_ai import menu

    listing = "\n".join(f"- {i['name']}" + (f": ₹{i['price_paise'] / 100:,.0f}" if i["price_paise"] else "")
                        for i in menu(20))
    prompt = (f"Business: {getattr(tenant, 'name', '')} ({template.label if template else 'a small business'}) in India.\n"
              f"Goal: {goal.strip()[:300] or 'bring customers back this week'}\n"
              + (f"Audience: {AUDIENCES.get(audience_key, '')}\n" if audience_key else "")
              + (offer_text + "\n" if offer_text else "")
              + (f"Their real services and products (mention a price only exactly as listed):\n{listing}\n"
                 if listing else "")
              + f"Write 3 different drafts in {LANG_NAMES.get(language, 'English')}. {rules[channel]}")
    message = llm.create(feature="ai.chat", model=settings.AI["FAST_MODEL"], max_tokens=1200, tools=[WRITE_TOOL],
                         system="You write marketing for small Indian businesses: honest, specific, never pushy, "
                                "no made-up claims or prices.",
                         messages=[{"role": "user", "content": prompt}])
    for block in message.content:
        if getattr(block, "type", "") == "tool_use":
            return [{"text": o.get("text", "")[:1000], "hashtags": o.get("hashtags", [])[:10],
                     "image_idea": o.get("image_idea", "")[:500], "subject": o.get("subject", "")[:150]}
                    for o in (block.input or {}).get("options", [])][:3]
    raise ValidationError({"detail": "Couldn't write drafts just now. Try again."})


# ---- AI images ----------------------------------------------------------------------------------------------------------

class ImagesUnavailable(Exception):
    pass


def make_image(prompt: str, *, quality: str = "medium", size: str = "1024x1024") -> str:
    """Generate a post image with OpenAI and keep it as public media. Returns its URL."""
    key = settings.OPENAI.get("API_KEY")
    if not key:
        raise ImagesUnavailable("no key")
    if quality not in ("low", "medium", "high") or size not in ("1024x1024", "1024x1536", "1536x1024"):
        raise ValidationError({"detail": "Pick a size and quality from the list."})
    credits.ensure_available("image.generate", {"images": 1})
    body = json.dumps({"model": settings.OPENAI["IMAGE_MODEL"], "prompt": prompt[:2000], "size": size,
                       "quality": quality, "n": 1}).encode()
    req = urllib.request.Request("https://api.openai.com/v1/images/generations", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        log.warning("OpenAI images returned %s: %s", e.code, (e.read() or b"")[:300])
        raise ImagesUnavailable(f"openai returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise ImagesUnavailable(str(e)) from None
    usage = data.get("usage") or {}
    record_cost(feature="image.generate", module="marketing", provider="openai", sku=settings.OPENAI["IMAGE_MODEL"],
                quantities={"input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0),
                            "images": 1})
    raw = base64.b64decode(data["data"][0]["b64_json"])
    name = default_storage.save(f"marketing/{timezone.localdate():%Y%m}/{uuid.uuid4().hex}.png", ContentFile(raw))
    return default_storage.url(name)


def influencer_results(collab) -> dict:
    from sales.models import Order

    agg = {"visits": 0, "revenue": 0}
    if collab.offer_id:
        agg = Order.objects.filter(offer_id=collab.offer_id, status=Order.Status.PAID).aggregate(
            visits=Count("id"), revenue=Sum("total_paise"))
    revenue = agg["revenue"] or 0
    visits = agg["visits"] or 0
    seen = collab.views or collab.reach or 0
    engaged = sum(x or 0 for x in (collab.likes, collab.comments, collab.shares, collab.saves))
    return {"visits": visits, "revenue_paise": revenue,
            "return_x": round(revenue / collab.fee_paise, 1) if collab.fee_paise else None,
            "views": collab.views, "reach": collab.reach,
            "engagement_pct": round(engaged * 100 / seen, 2) if seen and engaged else None,
            "cost_per_1000_views_paise": round(collab.fee_paise * 1000 / seen) if seen and collab.fee_paise else None,
            "cost_per_visit_paise": round(collab.fee_paise / visits) if visits and collab.fee_paise else None,
            "visits_per_1000_views": round(visits * 1000 / seen, 2) if seen else None}


def influencer_expense(collab, membership) -> None:
    from money.models import Expense, ExpenseCategory
    from tenancy.models import Location

    category = ExpenseCategory.objects.filter(main="marketing", is_active=True).first()
    location = Location.objects.filter(is_active=True).order_by("created_at").first()
    if collab.fee_paise <= 0 or category is None or location is None or Expense.objects.filter(
            source=Expense.Source.INFLUENCER, source_ref=str(collab.id)).exclude(status="void").exists():
        return
    Expense.objects.create(location=location, category=category, spent_on=collab.posted_on or timezone.localdate(),
                           amount_paise=collab.fee_paise, vendor=collab.name, paid_by=Expense.PaidBy.UPI,
                           status=Expense.Status.APPROVED, note=f"Influencer: {collab.handle} on {collab.platform}",
                           created_by=membership, decided_by=membership, decided_at=timezone.now(),
                           source=Expense.Source.INFLUENCER, source_ref=str(collab.id))
    record("marketing.influencer_paid", entity=collab, summary=f"{collab.name}: ₹{collab.fee_paise / 100:,.0f}")


INSIGHTS_TOOL = {
    "name": "post_insights",
    "description": "Copy the numbers shown on this post's insights screen.",
    "input_schema": {"type": "object", "properties": {
        "platform": {"type": "string", "enum": ["instagram", "youtube", "facebook", "other"]},
        "views": {"type": ["integer", "string"], "description": "Plays or views, as a whole number (12.4K = 12400)"},
        "reach": {"type": ["integer", "string"], "description": "Accounts reached, as a whole number"},
        "likes": {"type": ["integer", "string"]}, "comments": {"type": ["integer", "string"]},
        "shares": {"type": ["integer", "string"]}, "saves": {"type": ["integer", "string"]},
        "followers": {"type": ["integer", "string"]}}},
}


def _int(v):
    """12400, "12,400", "12.4K", "1.2M" or "1.2 lakh" -> a whole number; anything else -> None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    text = str(v).strip().lower().replace(",", "").replace(" ", "")
    scale = 1
    for suffix, mult in (("lakh", 100_000), ("cr", 10_000_000), ("k", 1_000), ("m", 1_000_000), ("l", 100_000)):
        if text.endswith(suffix):
            text, scale = text[: -len(suffix)], mult
            break
    try:
        return int(round(float(text) * scale))
    except ValueError:
        return None


def read_insights(image: bytes, media_type: str) -> dict:
    """The AI reads a screenshot of a reel's or video's insights (views, reach, likes...). Nothing is saved here."""
    import base64

    from ai import llm

    message = llm.create(
        feature="ai.vision", model=settings.AI["FAST_MODEL"], max_tokens=400, tools=[INSIGHTS_TOOL],
        system="You copy numbers from social media insights screenshots. Expand 12.4K to 12400 and 1.2M to 1200000. "
               "Leave out anything not shown.",
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.b64encode(image).decode()}},
            {"type": "text", "text": "Read the insights and call post_insights."}]}])
    for b in message.content:
        if getattr(b, "type", "") == "tool_use":
            d = dict(b.input or {})
            return {k: _int(d.get(k)) for k in ("views", "reach", "likes", "comments", "shares", "saves", "followers")}
    raise ValidationError({"detail": "Couldn't read that screenshot. Try one of the insights screen."})


def youtube_stats(url: str) -> dict:
    """Public view, like and comment counts of a YouTube video or Short (Google key with YouTube Data API on)."""
    import re
    import urllib.parse

    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", url or "")
    if not m:
        raise ValidationError({"post_url": "That isn't a YouTube video link."})
    key = settings.GOOGLE.get("PLACES_API_KEY", "")
    if not key:
        raise ImagesUnavailable("no google key")
    q = urllib.parse.urlencode({"part": "statistics", "id": m.group(1), "key": key})
    try:
        with urllib.request.urlopen(f"https://www.googleapis.com/youtube/v3/videos?{q}", timeout=15) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        log.warning("YouTube stats returned %s: %s", e.code, (e.read() or b"")[:200])
        raise ValidationError({"detail": "YouTube didn't answer. Turn on 'YouTube Data API v3' for the Google key, "
                                         "or upload a screenshot of the insights instead."}) from None
    items = data.get("items") or []
    if not items:
        raise ValidationError({"post_url": "That video isn't public or doesn't exist."})
    st = items[0].get("statistics") or {}
    record_cost(feature="google.youtube", module="marketing", provider="google", sku="youtube.videos",
                quantities={"requests": 1})
    return {"views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
            "comments": _int(st.get("commentCount"))}
