"""Credits: the only usage unit clients ever see (spec §18).

Rates are PLACEHOLDERS until pricing is decided. They are deliberately separate from the price book:
cost (what we pay) and credits (what the client is charged) move independently, and the gap is margin.
Features not listed here are included in the plan and never use credits (e.g. sign-in OTPs).
"""

import math
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import ROUND_HALF_UP, Decimal

from django.db import connection
from django.db.models import Sum
from django.utils import timezone

from core.context import (
    current_membership_id,
    current_tenant_id,
    current_user_id,
    request_meta,
    tenant_context,
)

RATE_VERSION = "2026-11-21.1"
TRIAL_CREDITS = 500

# milli-credits per unit (1 credit = 1000 milli-credits)
CREDIT_RATES: dict[str, dict[str, Decimal]] = {
    # AI Manager: a typical chat turn (about 3,000 input + 500 output tokens) uses about 2 credits.
    "ai.chat": {"input_tokens": Decimal("0.4"), "output_tokens": Decimal("2")},
    "ai.brief": {"input_tokens": Decimal("0.4"), "output_tokens": Decimal("2")},
    "ai.proposal": {"input_tokens": Decimal("0.4"), "output_tokens": Decimal("2")},
    "ai.vision": {"input_tokens": Decimal("0.05"), "output_tokens": Decimal("0.25")},
    # Focus mode voice: about 20 credits for a minute of Vidhura talking.
    "ai.realtime": {"text_input_tokens": Decimal("0.35"), "cached_input_tokens": Decimal("0.04"),
                    "audio_input_tokens": Decimal("2.8"), "text_output_tokens": Decimal("1.4"),
                    "audio_output_tokens": Decimal("5.5")},
    "voice.stt": {"seconds": Decimal("50")},  # 3 credits per minute
    "voice.tts": {"characters": Decimal("8")},  # a 300-character reply is about 2.4 credits
    "image.generate": {"images": Decimal("5000")},
    "whatsapp.marketing": {"messages": Decimal("1000")},
    "email.marketing": {"messages": Decimal("100")},
    "email.transactional": {"messages": Decimal("50")},
    "whatsapp.utility": {"messages": Decimal("300")},
    "sms.campaign": {"messages": Decimal("300")},
}

FEATURE_LABELS = {
    "ai.chat": "AI Manager chats",
    "ai.brief": "Morning briefs",
    "ai.proposal": "AI proposals",
    "ai.vision": "Camera checks",
    "ai.realtime": "Focus mode voice",
    "voice.stt": "Voice (listening)",
    "voice.tts": "Voice (speaking)",
    "image.generate": "AI images",
    "whatsapp.marketing": "WhatsApp offers",
    "email.marketing": "Offer emails",
    "email.transactional": "Bills and reports by email",
    "whatsapp.utility": "WhatsApp receipts and reminders",
    "sms.campaign": "SMS campaigns",
}


# One use of each feature, for the usage log and the audit log ("AI answer: 2.4 credits").
USE_LABELS = {
    "ai.chat": "AI answer",
    "ai.brief": "Morning brief",
    "ai.proposal": "AI idea",
    "ai.vision": "AI reading a photo",
    "ai.realtime": "Focus mode voice",
    "voice.stt": "Voice (listening)",
    "voice.tts": "Voice (speaking)",
    "image.generate": "AI image",
    "whatsapp.marketing": "WhatsApp offer",
    "email.marketing": "Offer email",
    "email.transactional": "Bill or report by email",
    "whatsapp.utility": "WhatsApp receipt or reminder",
    "sms.campaign": "SMS campaign",
}


class InsufficientCredits(Exception):
    pass


def paise_per_credit() -> Decimal:
    """What one credit is worth, in paise before GST: the smallest pack's price per credit (₹499 / 500 today).

    The one place every "≈ ₹" next to credits comes from, for clients and for our own margin numbers.
    """
    from .purchases import PACKS

    amount, price, _ = min(PACKS.values(), key=lambda pack: pack[0])
    return Decimal(price) / Decimal(amount)


def value_paise(milli: int) -> int:
    """Credits (in milli-credits) as rupees, in whole paise."""
    return int((Decimal(abs(milli)) * paise_per_credit() / 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def rupees_text(paise: int) -> str:
    return f"₹{paise / 100:,.2f}"


def used_in_request(request_id: str | None = None) -> int:
    """Milli-credits the current request used: every cost event it recorded carries its request id."""
    from .models import CreditEntry

    meta = request_meta()
    rid = request_id or (meta.request_id if meta else "")
    if not rid or current_tenant_id() is None:
        return 0
    total = CreditEntry.objects.filter(kind="consume", cost_event__request_id=rid).aggregate(m=Sum("amount_milli"))["m"]
    return -(total or 0)


def spent(milli: int) -> dict:
    """What a reply cost, as the API returns it next to the reply (credits as a decimal string, e.g. "2.400")."""
    return {"credits_used": str(to_credits(milli)), "credits_value_paise": value_paise(milli)}


def to_credits(milli: int) -> Decimal:
    return (Decimal(milli) / 1000).quantize(Decimal("0.001"))


def is_billable(feature: str) -> bool:
    return feature in CREDIT_RATES


def credits_for(feature: str, quantities: dict) -> int:
    rates = CREDIT_RATES.get(feature, {})
    milli = sum(rates.get(unit, Decimal(0)) * Decimal(str(q)) for unit, q in quantities.items())
    return math.ceil(milli)


def _account():
    from .models import CreditAccount

    return CreditAccount.objects.select_for_update().get()


def grant(milli: int, *, kind: str = "grant", note: str = "") -> None:
    from .models import CreditAccount, CreditEntry

    account, _ = CreditAccount.objects.get_or_create()
    account = _account()
    account.balance_milli += milli
    account.save(update_fields=["balance_milli", "updated_at"])
    CreditEntry.objects.create(
        kind=kind, amount_milli=milli, balance_after_milli=account.balance_milli, rate_version=RATE_VERSION, note=note
    )


def consume(feature: str, quantities: dict, *, cost_event=None, simulated: bool = False) -> int:
    """Use credits for a paid action. Called by record_cost() inside the active tenant."""
    from .models import CreditEntry

    milli = credits_for(feature, quantities)
    if milli <= 0:
        return 0
    account = _account()
    account.balance_milli -= milli
    account.save(update_fields=["balance_milli", "updated_at"])
    entry = CreditEntry.objects.create(
        kind="consume",
        amount_milli=-milli,
        balance_after_milli=account.balance_milli,
        feature=feature,
        quantities=quantities,
        cost_event=cost_event,
        rate_version=RATE_VERSION,
        simulated=simulated,
    )
    _audit_use(entry)
    return milli


# ---- every use of credits goes into the audit log ---------------------------------------------------------------------
#
# Inside an API request the uses are gathered and written once, when the view is done: an answer that took three
# model calls is one line ("AI answer: 2.4 credits"), not three. Anywhere else (a background thread such as the
# WhatsApp offer drip, a management command) each use is written straight away, in the same transaction as the
# ledger entry, so it can never be counted twice or lost on its own.

_batch: ContextVar[dict | None] = ContextVar("credit_audit_batch", default=None)


def _audit_use(entry) -> None:
    pending = _batch.get()
    if pending is None:
        _write_audit(entry.feature, -entry.amount_milli, 1, entry)
        return
    key = (current_tenant_id(), current_user_id(), current_membership_id(), entry.feature)
    pending.setdefault(key, []).append(entry.id)


def _write_audit(feature: str, milli: int, uses: int, entry) -> None:
    from audit.services import record

    paise = value_paise(milli)
    credits = to_credits(milli)
    shown = credits.quantize(Decimal("0.01")).normalize() if credits >= Decimal("0.01") else credits.normalize()
    record("credits.used", entity=entry,
           summary=f"{USE_LABELS.get(feature, feature)}: {shown:f} credits (≈ {rupees_text(paise)})",
           after={"feature": feature, "credits": float(credits), "value_paise": paise, "uses": uses})


@contextmanager
def audit_batch() -> Iterator[None]:
    """Gather the credit uses of one request into one audit line per person and feature (see AppViewMixin)."""
    token = _batch.set({})
    try:
        yield
        pending = _batch.get() or {}
        if pending and not (connection.in_atomic_block and connection.needs_rollback):
            _flush(pending)
    finally:
        _batch.reset(token)


def _flush(pending: dict) -> None:
    here = (current_tenant_id(), current_user_id(), current_membership_id())
    for (tenant_id, user_id, membership_id, feature), ids in pending.items():
        if (tenant_id, user_id, membership_id) == here and connection.in_atomic_block:
            _flush_one(feature, ids)
        else:  # used under another context: write it under the one it was used in
            with tenant_context(tenant_id, user_id, membership_id):
                _flush_one(feature, ids)


def _flush_one(feature: str, ids: list) -> None:
    """One line for these uses, from the ledger itself (a use undone by a rolled-back savepoint is not there)."""
    from .models import CreditEntry

    entries = list(CreditEntry.objects.filter(id__in=ids).order_by("created_at"))
    if entries:
        _write_audit(feature, -sum(e.amount_milli for e in entries), len(entries), entries[-1])


def ensure_available(feature: str, estimated_quantities: dict) -> None:
    """Check before an expensive action. Raises InsufficientCredits if the balance cannot cover it."""
    from .models import CreditAccount

    if not is_billable(feature):
        return
    account = CreditAccount.objects.get()
    if account.balance_milli < credits_for(feature, estimated_quantities):
        raise InsufficientCredits(feature)


def summary() -> dict:
    """What the client sees: balance, allowance, this month's use by feature. No rupee costs."""
    from .models import CreditAccount, CreditEntry

    if current_tenant_id() is None:
        raise RuntimeError("summary() needs an active tenant")
    account, _ = CreditAccount.objects.get_or_create()
    month_start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = (
        CreditEntry.objects.filter(kind="consume", created_at__gte=month_start)
        .values("feature")
        .annotate(milli=Sum("amount_milli"))
        .order_by("milli")
    )
    by_feature = [
        {"feature": row["feature"], "label": FEATURE_LABELS.get(row["feature"], row["feature"]), "credits": to_credits(-row["milli"])}
        for row in used
    ]
    used_total = sum((-row["milli"] for row in used), 0)
    allowance = account.monthly_allowance_milli
    return {
        "balance": to_credits(account.balance_milli),
        "monthly_allowance": to_credits(allowance),
        "used_this_month": to_credits(used_total),
        "low_balance": allowance > 0 and used_total >= allowance * 0.8,
        "by_feature": by_feature,
        "rates": [
            {"feature": f, "label": FEATURE_LABELS.get(f, f), "per_unit": {u: str(r / 1000) for u, r in rates.items()}}
            for f, rates in CREDIT_RATES.items()
        ],
    }
