"""One receipt payload for every output: the thermal print, the screen and the digital receipt (spec M5)."""

from decimal import Decimal
from urllib.parse import quote

from django.utils import timezone

from core.validators import mask_phone

from . import gst
from .models import Order
from .services import sales_settings


def _title(order: Order) -> str:
    if order.gst_scheme == "composition":
        return "Bill of Supply"
    if order.gst_scheme == "regular" and order.seller_gstin:
        return "Tax Invoice"
    return "Bill"


def tax_breakup(order: Order) -> list[dict]:
    rows: dict[int, dict] = {}
    for line in order.lines.all():
        row = rows.setdefault(line.tax_bp, {"taxable_paise": 0, "tax_paise": 0})
        row["taxable_paise"] += line.taxable_paise
        row["tax_paise"] += line.tax_paise
    out = []
    for bp, row in sorted(rows.items()):
        if order.is_interstate:
            cgst = sgst = 0
            igst = row["tax_paise"]
        else:
            cgst = gst.rnd(Decimal(row["tax_paise"]) / 2)
            sgst, igst = row["tax_paise"] - cgst, 0
        out.append({"rate_pct": bp / 100, "taxable_paise": row["taxable_paise"], "cgst_paise": cgst,
                    "sgst_paise": sgst, "igst_paise": igst})
    return out


def build_receipt(order: Order, *, show_phone: bool = False) -> dict:
    settings = sales_settings()
    loc = order.location
    tenant = order.location.tenant if hasattr(loc, "tenant") else None
    paid_at = timezone.localtime(order.paid_at or order.created_at)
    payments = []
    for p in order.payments.all():
        change = (p.tendered_paise - p.amount_paise) if p.tendered_paise is not None else 0
        payments.append({"method": p.method, "amount_paise": p.amount_paise, "tendered_paise": p.tendered_paise,
                         "change_paise": max(change, 0)})
    due = order.total_paise
    upi = None
    if settings.upi_vpa:
        uri = (f"upi://pay?pa={quote(settings.upi_vpa)}&pn={quote(settings.upi_name or (tenant.name if tenant else ''))}"
               f"&am={due / 100:.2f}&cu=INR&tn={quote(order.bill_number or 'Bill')}")
        upi = {"vpa": settings.upi_vpa, "name": settings.upi_name, "uri": uri}
    return {
        "id": str(order.id),
        "title": _title(order),
        "status": order.status,
        "business": {"name": tenant.name if tenant else "", "legal_name": tenant.legal_name if tenant else ""},
        "location": {"name": loc.name, "address": ", ".join(x for x in [loc.address_line1, loc.address_line2] if x),
                     "city": loc.city, "pincode": loc.pincode, "state_code": loc.state_code, "phone": loc.phone,
                     "gstin": order.seller_gstin, "fssai": loc.fssai_number},
        "bill_number": order.bill_number,
        "token": order.token,
        "mode": order.mode,
        "mode_label": order.get_mode_display(),
        "date": paid_at.isoformat(),
        "cashier": order.created_by.user.name if order.created_by_id and order.created_by.user else "",
        "customer": {"name": order.customer_name,
                     "phone": order.customer_phone if show_phone else mask_phone(order.customer_phone)},
        "buyer_gstin": order.buyer_gstin,
        "place_of_supply": order.place_of_supply,
        "resource": order.resource.name if order.resource_id else "",
        "lines": [{"name": li.name, "hsn": li.hsn_code, "qty": str(li.qty.normalize()), "unit_price_paise": li.unit_price_paise,
                   "tax_pct": li.tax_bp / 100, "discount_paise": li.discount_paise, "total_paise": li.total_paise}
                  for li in order.lines.all()],
        "totals": {"gross_paise": order.gross_paise, "discount_paise": order.discount_paise,
                   "taxable_paise": order.taxable_paise, "cgst_paise": order.cgst_paise, "sgst_paise": order.sgst_paise,
                   "igst_paise": order.igst_paise, "round_off_paise": order.round_off_paise,
                   "total_paise": order.total_paise, "refunded_paise": order.refunded_paise},
        "tax_breakup": tax_breakup(order),
        "amount_in_words": gst.amount_in_words(order.total_paise),
        "payments": payments,
        "offer_code": order.offer.code if order.offer_id else "",
        "discount_reason": order.discount_reason,
        "void_reason": order.void_reason,
        "upi": upi,
        "feedback_path": _feedback_path(order),
        "art": None,  # receipt pictures were removed; the key stays for older screens
        "footer": settings.receipt_footer,
        "ad": _ad(order),
    }


def _ad(order) -> dict | None:
    """The partner or own promotion printed at the bottom of this bill (the same bill always shows the same one)."""
    if order.status != "paid":
        return None
    from ads.services import brief, pick

    return brief(pick("receipt", order.bill_seq or 0))


def _feedback_path(order) -> str:
    """'Rate your visit': a signed link on every paid bill (the page turns it into a QR code)."""
    if order.status != "paid":
        return ""
    from feedback.services import link_token

    return f"/r/{link_token(order)}"
