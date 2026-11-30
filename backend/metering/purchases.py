"""Buying credits: pick a pack, pay by UPI (Cashfree), and the credits land as soon as the payment is confirmed.

The pack's price (with GST) goes into Expenses as software, so the profit and loss sees what Vidhura costs.
Prices are placeholders until the pricing is final.
"""

import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record

from . import credits
from .models import CreditPurchase

GST_PCT = 18
# key: (credits, price before GST in paise, label)
PACKS = {
    "small": (500, 49_900, "500 credits"),
    "medium": (1_100, 99_900, "1,100 credits (10% extra)"),
    "large": (2_400, 1_99_900, "2,400 credits (20% extra)"),
}


def packs() -> list[dict]:

    out = []
    for key, (amount, price, label) in PACKS.items():
        gst = price * GST_PCT // 100
        out.append({"key": key, "credits": amount, "label": label, "price_paise": price, "gst_paise": gst,
                    "total_paise": price + gst, "paise_per_credit": round(price / amount)})
    return out


def buy(pack: str, membership) -> CreditPurchase:
    """Start a purchase: a UPI QR for the pack's price with GST."""
    from sales import upi

    if pack not in PACKS:
        raise ValidationError({"pack": "Pick a pack."})
    amount, price, label = PACKS[pack]
    gst = price * GST_PCT // 100
    purchase = CreditPurchase.objects.create(
        pack=pack, credits=amount, price_paise=price, gst_paise=gst, amount_paise=price + gst,
        gateway_order_id=f"vcr_{uuid.uuid4().hex[:20]}", note=f"Vidhura {label}", created_by=membership,
        expires_at=timezone.now() + timedelta(minutes=15))
    upi.create_qr(purchase, membership.user.phone if membership and membership.user_id else "")
    record("credits.purchase_started", entity=purchase, summary=f"Buying {label} for ₹{purchase.amount_paise / 100:,.2f}")
    return purchase


def refresh(purchase: CreditPurchase) -> CreditPurchase:
    """Ask the gateway whether it was paid; add the credits once."""
    from sales import upi

    if purchase.status == "pending":
        upi.refresh(purchase)
    if purchase.status == "paid" and not purchase.credited_at:
        _complete(purchase)
        purchase.refresh_from_db()
    return purchase


@transaction.atomic
def _complete(purchase: CreditPurchase) -> None:
    from money.models import Expense, ExpenseCategory
    from tenancy.models import Location

    purchase = CreditPurchase.objects.select_for_update().get(id=purchase.id)
    if purchase.credited_at:
        return
    credits.grant(purchase.credits * 1000, kind="purchase", note=purchase.note)
    year = timezone.localdate().year
    seq = CreditPurchase.objects.filter(credited_at__year=year).count() + 1
    purchase.invoice_number = f"VCR/{year}/{seq:05d}"
    purchase.credited_at = timezone.now()
    purchase.save(update_fields=["invoice_number", "credited_at", "updated_at"])
    category = (ExpenseCategory.objects.filter(main="admin", is_active=True, name__icontains="software").first()
                or ExpenseCategory.objects.filter(main="admin", is_active=True).first())
    location = Location.objects.filter(is_active=True).order_by("created_at").first()
    if category and location:
        Expense.objects.create(
            location=location, category=category, spent_on=timezone.localdate(), amount_paise=purchase.amount_paise,
            gst_paise=purchase.gst_paise, vendor="Vidhura", bill_number=purchase.invoice_number,
            paid_by=Expense.PaidBy.UPI, status=Expense.Status.APPROVED, created_by=purchase.created_by,
            note=purchase.note, source=Expense.Source.CREDITS, source_ref=str(purchase.id))
    record("credits.purchased", entity=purchase,
           summary=f"{purchase.credits:,} credits added (₹{purchase.amount_paise / 100:,.2f}, {purchase.invoice_number})")
