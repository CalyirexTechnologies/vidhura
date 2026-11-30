"""Versioned price book (spec §18).

Every price is a PLACEHOLDER (verified=False) until it is checked against a real invoice or the
provider's current price page. Each CostEvent stores the version and the verified flag it used,
so reports can show how much of the cost is still estimated.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings

PRICE_VERSION = "2026-11-21.1"


@dataclass(frozen=True)
class Price:
    currency: str  # what the provider bills in
    per_unit_micros: dict[str, int] = field(default_factory=dict)  # unit -> price per unit x 1,000,000
    verified: bool = False
    note: str = ""


def _per_million_tokens(usd: str) -> int:
    """$ per 1M tokens -> micro-dollars per token (1 micro-dollar = $0.000001)."""
    return int(Decimal(usd))


PRICES: dict[tuple[str, str], Price] = {
    # Dev echo: nothing is sent, nothing is charged. Recorded so dev traffic is visible.
    ("dev-echo", "otp.message"): Price("INR", {"messages": 0}, verified=True, note="Dev only, never charged"),
    # OTP over SMS. Placeholder until the MSG91 rate card is confirmed.
    ("msg91", "otp.message"): Price("INR", {"messages": 200_000}, note="Placeholder Rs 0.20/SMS, confirm with MSG91"),
    # WhatsApp and SMS through MSG91. Placeholders until the MSG91 / Meta rate card is confirmed.
    ("wppconnect", "whatsapp.message"): Price("INR", {"messages": 0}, note="Own WhatsApp number via WhatsApp Web"),
    ("gmail", "email.message"): Price("INR", {"messages": 0}, note="Gmail/Workspace SMTP: no per-message charge"),
    ("dev-echo", "email.message"): Price("INR", {"messages": 0}, note="Preview only, nothing sent"),
    ("msg91", "whatsapp.marketing"): Price("INR", {"messages": 880_000}, note="Placeholder Rs 0.88/message"),
    ("msg91", "whatsapp.utility"): Price("INR", {"messages": 150_000}, note="Placeholder Rs 0.15/message"),
    ("msg91", "whatsapp.authentication"): Price("INR", {"messages": 150_000}, note="Placeholder Rs 0.15/message"),
    ("msg91", "sms.transactional"): Price("INR", {"messages": 200_000}, note="Placeholder Rs 0.20/SMS"),
    # Sarvam voice: pay-as-you-go list prices (excl. GST) from docs.sarvam.ai/api-reference-docs/pricing, 2026-11-21.
    ("sarvam", "saaras:v4"): Price("INR", {"seconds": 8_167}, note="Rs 0.49/min speech to text, per second"),
    ("sarvam", "bulbul:v3"): Price("INR", {"characters": 3_000}, note="Rs 3 per 1,000 characters"),
    ("sarvam", "bulbul:v4-flash"): Price("INR", {"characters": 2_000}, note="Rs 2 per 1,000 characters"),
    # Google Places (New): list prices per 1,000 requests, before the monthly free usage; placeholders.
    ("google", "places.autocomplete"): Price("USD", {"requests": 2_830}, note="$2.83 per 1,000 autocomplete requests"),
    ("google", "places.details.enterprise"): Price("USD", {"requests": 20_000}, note="$20 per 1,000 (Enterprise fields)"),
    ("google", "places.details.atmosphere"): Price("USD", {"requests": 25_000}, note="$25 per 1,000 (with reviews)"),
    # OpenAI images (marketing studio). Placeholder token prices; confirm on the OpenAI pricing page.
    # Focus mode two-way voice. Placeholders at the published realtime rates ($ per 1M tokens); confirm on the invoice.
    ("openai", "gpt-realtime-2.1"): Price("USD", {"text_input_tokens": 4, "cached_input_tokens": 0,
                                                  "audio_input_tokens": 32, "text_output_tokens": 16,
                                                  "audio_output_tokens": 64}, note="Placeholder realtime rates"),
    ("openai", "gpt-realtime-2.1-mini"): Price("USD", {"text_input_tokens": 1, "cached_input_tokens": 0,
                                                       "audio_input_tokens": 10, "text_output_tokens": 3,
                                                       "audio_output_tokens": 20}, note="Placeholder realtime rates"),
    ("openai", "gpt-5.4"): Price("USD", {"input_tokens": 3, "output_tokens": 15},
                                note="Placeholder: the AI backup when Bedrock is down; check against invoices"),
    ("openai", "gpt-5.4-mini"): Price("USD", {"input_tokens": 1, "output_tokens": 5},
                                     note="Placeholder: the fast AI backup; check against invoices"),
    ("openai", "gpt-4o-mini-tts"): Price("USD", {"characters": 15}, note="Placeholder: about $15 per million characters"),
    ("openai", "gpt-image-2"): Price("USD", {"input_tokens": 5, "output_tokens": 40, "images": 0},
                                     note="Placeholder $5 / $40 per 1M tokens"),
    # Cashfree UPI: zero fee (MDR) on UPI for most small merchants; confirm against the Cashfree plan.
    ("cashfree", "upi.qr"): Price("INR", {"transactions": 0}, note="UPI MDR is usually zero; confirm plan"),
    # Claude on Bedrock. Placeholders use Anthropic's first-party list prices; Bedrock bills separately.
    ("bedrock", "us.anthropic.claude-sonnet-5-5"): Price(
        "USD",
        {"input_tokens": _per_million_tokens("2"), "output_tokens": _per_million_tokens("10")},
        note="Placeholder from first-party $2/$10 per MTok; confirm Bedrock pricing",
    ),
    ("bedrock", "us.anthropic.claude-haiku-5-5"): Price(
        "USD",
        {"input_tokens": _per_million_tokens("0.10"), "output_tokens": _per_million_tokens("0.50")},
        note="Placeholder from first-party $0.10/$0.50 per MTok (prompts up to 100K); confirm Bedrock pricing",
    ),
}


def fx_to_inr(currency: str) -> Decimal:
    if currency == "INR":
        return Decimal(1)
    rates = getattr(settings, "METERING_FX_TO_INR", {})
    if currency not in rates:
        raise KeyError(f"No FX rate configured for {currency}")
    return Decimal(str(rates[currency]))


def lookup(provider: str, sku: str) -> Price | None:
    return PRICES.get((provider, sku))
