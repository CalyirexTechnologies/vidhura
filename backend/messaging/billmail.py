"""The bill by email, in the shared email design: the business and outlet, a warm thank-you, the receipt (items,
subtotal, discount, the GST split, a big total, how it was paid, the bill number and date), a "Rate your visit" button
only when the app has a public address, and a plain-text copy. No long or private link is ever shown."""

from __future__ import annotations

from django.utils import timezone
from django.utils.html import escape

from . import email as mail
from .billcard import METHODS, public_base


def _money(paise: int) -> str:
    rupees = (paise or 0) / 100
    return f"₹{rupees:,.2f}" if paise % 100 else f"₹{rupees:,.0f}"


def _when(order) -> str:
    t = timezone.localtime(order.paid_at or order.created_at)
    return f"{t:%a}, {t.day} {t:%b} {t.year}, {t.hour % 12 or 12}:{t:%M} {'am' if t.hour < 12 else 'pm'}"


def _pct(value) -> str:
    text = f"{float(value):g}"
    return f"{text}%"


def _row(label: str, value: str, *, strong: bool = False, muted: str = "") -> str:
    size, weight, color = (17, 800, mail.INK) if strong else (14, 400, mail.INK_2)
    note = f'<span style="color:{mail.MUTED}"> · {escape(muted)}</span>' if muted else ""
    pad = "10px 0 0" if strong else "3px 0"
    return (f'<tr><td style="padding:{pad};font-family:{mail.FONT};font-size:{size}px;font-weight:{weight};'
            f'color:{color}">{escape(label)}{note}</td><td align="right" style="padding:{pad};font-family:{mail.FONT};'
            f'font-size:{size}px;font-weight:{weight};color:{color};white-space:nowrap">{escape(value)}</td></tr>')


def rate_url(order) -> str:
    """The public "Rate your visit" page, or '' while the app's address isn't public (never a LAN link)."""
    base = public_base()
    if not base:
        return ""
    from feedback.services import link_token

    return f"{base}/r/{link_token(order)}"


def build(order, words: str = "", *, business: str = "") -> tuple[str, str, str]:
    """(subject, html, text) for one paid bill. `words` are the message's own words (a template or the owner's),
    shown as they are above the receipt."""
    from sales.receipts import build_receipt
    from tenancy.models import Tenant

    business = business or Tenant.objects.get(id=order.tenant_id).name
    r = build_receipt(order, show_phone=False)
    tot = r["totals"]
    name = ((order.customer.name if order.customer_id else "") or order.customer_name or "").split(" ")[0]
    methods = []
    for pay in r.get("payments", []):
        word = METHODS.get(pay.get("method"), pay.get("method") or "")
        if word and word not in methods:
            methods.append(word)
    how = " and ".join(methods)
    total = _money(order.total_paise)

    items = "".join(
        f'<tr><td style="padding:7px 0;font-family:{mail.FONT};font-size:15px;color:{mail.INK}">'
        f'<div style="font-weight:600">{escape(str(ln.get("name", "")))}</div>'
        f'<div style="font-size:12px;color:{mail.MUTED}">{escape(str(ln.get("qty", "")))} × '
        f'{_money(ln.get("unit_price_paise") or 0)}</div></td>'
        f'<td align="right" valign="top" style="padding:7px 0;font-family:{mail.FONT};font-size:15px;font-weight:600;'
        f'color:{mail.INK};white-space:nowrap">{_money((ln.get("total_paise") or 0) + (ln.get("discount_paise") or 0))}'
        f'</td></tr>' for ln in r.get("lines", []))
    sums = [_row("Subtotal", _money(tot["gross_paise"]))]
    if tot.get("discount_paise"):
        sums.append(_row("Discount", "−" + _money(tot["discount_paise"]), muted=r.get("discount_reason") or ""))
    tax = (tot.get("cgst_paise") or 0) + (tot.get("sgst_paise") or 0) + (tot.get("igst_paise") or 0)
    if tax:
        sums.append(_row("Taxable value", _money(tot["taxable_paise"])))
        rates = r.get("tax_breakup") or []
        one = len(rates) == 1
        half = _pct(float(rates[0]["rate_pct"]) / 2) if one else ""
        if tot.get("igst_paise"):
            sums.append(_row(f"IGST {_pct(rates[0]['rate_pct'])}" if one else "IGST", _money(tot["igst_paise"])))
        if tot.get("cgst_paise"):
            sums.append(_row(f"CGST {half}".strip(), _money(tot["cgst_paise"])))
        if tot.get("sgst_paise"):
            sums.append(_row(f"SGST {half}".strip(), _money(tot["sgst_paise"])))
    if tot.get("round_off_paise"):
        sums.append(_row("Round off", ("+" if tot["round_off_paise"] > 0 else "−")
                         + _money(abs(tot["round_off_paise"]))))
    sums.append(_row("Total", total, strong=True))
    rule = f'<tr><td colspan="2" style="padding:12px 0 8px"><div style="height:1px;background:{mail.RULE};line-height:1px;font-size:1px">&nbsp;</div></td></tr>'
    meta = " · ".join(x for x in (f"Paid by {how}" if how else "", _when(order)) if x)
    receipt = (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="background:#faf7f3;border:1px solid {mail.RULE};border-radius:14px"><tr><td style="padding:20px 20px 18px">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        f'<tr><td colspan="2" style="font-family:{mail.FONT};font-size:12px;font-weight:700;letter-spacing:.06em;'
        f'text-transform:uppercase;color:{mail.MUTED}">Total paid</td></tr>'
        f'<tr><td colspan="2" style="padding:2px 0 4px;font-family:{mail.FONT};font-size:36px;line-height:1.15;'
        f'font-weight:800;color:{mail.INK}">{total}</td></tr>'
        f'<tr><td colspan="2" style="font-family:{mail.FONT};font-size:14px;color:{mail.INK_2}">{escape(meta)}</td></tr>'
        f'<tr><td colspan="2" style="padding-top:2px;font-family:{mail.FONT};font-size:13px;color:{mail.MUTED}">'
        f'Bill {escape(order.bill_number)}</td></tr>'
        f'{rule}{items}{rule}{"".join(sums)}</table></td></tr></table>')

    points = ""
    if order.customer_id:
        try:
            from loyalty.services import balance, program

            if program().is_active:
                n = balance(order.customer)
                if n > 0:
                    points = mail.p(f"You have <strong>{n:,} loyalty points</strong> at {escape(business)}. Use them on "
                                    "your next visit.", size=14, margin="18px 0 0")
        except Exception:  # noqa: BLE001 - points are a nicety; the bill goes without them
            points = ""
    rate = rate_url(order)
    cta = (f'<div style="height:22px;line-height:22px">&nbsp;</div>{mail.p("How was your visit? It takes ten seconds and goes straight to the owner.", size=14, margin="0 0 10px")}'
           f'{mail.button("Rate your visit", rate)}') if rate else ""
    gstin = (r.get("location") or {}).get("gstin") or ""
    greeting = mail.p(f"Thank you for visiting, {escape(name)}!" if name else "Thank you for visiting!",
                      size=17, color=mail.INK, weight=700, margin="0 0 8px")
    body = (greeting + (mail.paragraphs(words) if words.strip() else "") + receipt + points + cta
            + mail.p("We hope to see you again soon.", size=14, margin="22px 0 0"))
    outlet = (r.get("location") or {}).get("name") or ""
    footer = f"GSTIN {escape(gstin)} · Tax invoice {escape(order.bill_number)}" if gstin else ""
    html = mail.layout(business, "Your bill", body, footer, outlet=outlet,
                       preheader=f"{total} paid{(' by ' + how) if how else ''} · bill {order.bill_number}")
    lines = [f"Thank you for visiting, {name}!" if name else "Thank you for visiting!", ""]
    if words.strip():
        lines += [words.strip(), ""]
    lines += [f"{business}" + (f", {outlet}" if outlet else ""), f"Bill {order.bill_number} · {_when(order)}", ""]
    for ln in r.get("lines", []):
        lines.append(f"{ln.get('name')}  {ln.get('qty')} × {_money(ln.get('unit_price_paise') or 0)}  "
                     f"{_money((ln.get('total_paise') or 0) + (ln.get('discount_paise') or 0))}")
    lines += ["", f"Total: {total}" + (f" (paid by {how})" if how else "")]
    if rate:
        lines.append(f"Rate your visit: {rate}")
    lines += ["", "We hope to see you again soon.", f"Sent by {business} with Vidhura"]
    subject = f"Your bill from {business} · {total}"
    return subject, html, "\n".join(lines)
