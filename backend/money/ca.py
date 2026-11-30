"""The pack a chartered accountant asks for every month or quarter: who the business is, GST return figures
(GSTR-1 and GSTR-3B), the sales, purchase, expense and salary registers, receipts by payment mode, the cash book,
who owes the business and whom it owes (as at the end of the period), closing stock and the profit and loss.
One summary on screen; one ZIP of spreadsheets (CSV, opens in Excel) to send.

Figures come from the same records the app shows. This prepares the numbers; filing stays with the accountant.

GST rules applied here (each is a constant below so it can be read and changed in one place):
- Input tax credit (ITC) is not set off where the outward supply's rate is conditional on not taking it, e.g. a
  restaurant service at 5% (SAC 9963, Sl. 7(ii) of Notification 11/2017-Central Tax (Rate)). It is shown as
  ineligible, with the reason. A composition dealer takes no ITC at all (s.10(4) CGST Act).
- Rent paid by a registered person to an unregistered landlord for property other than a residential dwelling is
  taxed under reverse charge at 18% from 10 Oct 2024 (Notification 09/2024-CT(Rate)); composition dealers are out
  of it from 16 Jan 2025 (Notification 07/2025-CT(Rate)). Reverse-charge tax is paid in cash (s.49(4) with s.2(82)).
- Output tax is net of credit notes (s.34). B2B credit notes go to CDNR; B2C ones reduce B2CS, except credit notes
  on inter-state B2C invoices above ₹1 lakh, which go to CDNUR.
"""

import csv
import io
import json
import zipfile
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, Sum
from django.utils import timezone

STATE_NAMES = {"29": "Karnataka", "27": "Maharashtra", "33": "Tamil Nadu", "36": "Telangana", "32": "Kerala",
               "07": "Delhi", "24": "Gujarat", "09": "Uttar Pradesh", "19": "West Bengal", "37": "Andhra Pradesh",
               "30": "Goa", "06": "Haryana", "08": "Rajasthan", "23": "Madhya Pradesh", "03": "Punjab"}

# Outward supplies whose rate is conditional on not taking input tax credit: (SAC prefix, rate in basis points, why).
NO_ITC_RULES = [
    ("9963", 500, "Restaurant service at 5% (Sl. 7(ii), Notification 11/2017-Central Tax (Rate), as amended): the "
                  "2.5% CGST + 2.5% SGST rate applies only if input tax credit on goods and services used to supply "
                  "it is not taken. GST paid on purchases, expenses and reverse charge is a cost, not a credit."),
]
COMPOSITION_REASON = "Composition scheme: no input tax credit (s.10(4) CGST Act)."
NO_GSTIN_REASON = "Supplier's GSTIN not recorded: no valid tax invoice for credit (s.16(2)(a))."
# Composition tax on turnover, by what is sold: restaurant service 5%, other services 6% (s.10(2A)), goods 1%.
COMPOSITION_BP = {"restaurant": 500, "services": 600, "goods": 100}

RCM_RENT_FROM = date(2024, 10, 10)  # Notification 09/2024-CT(Rate), Sl. 5AB of Notification 13/2017-CT(Rate)
RCM_RENT_COMPOSITION_OUT_FROM = date(2025, 1, 16)  # Notification 07/2025-CT(Rate)
RCM_RENT_BP = 1800
B2CL_LIMIT_PAISE = 100_000_00  # inter-state B2C invoices above ₹1 lakh are B2CL (from 1 Aug 2024)

SAC_NAMES = {
    "996331": "Services by restaurants, cafes and similar eating facilities, incl. takeaway",
    "996332": "Services by canteens and other eating places",
    "996334": "Outdoor catering services",
    "996335": "Catering services in exhibition halls, events, marriage halls and other places",
}
MODE_NAMES = {"dine_in": "Dine-in", "takeaway": "Takeaway", "counter": "Counter", "delivery": "Delivery",
              "appointment": "Appointment", "on_site": "On site"}


def _range(start: date, end: date):
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(start, time.min), tz),
            timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz))


def _r(paise) -> str:
    return f"{(paise or 0) / 100:.2f}"


def _rnd(value) -> int:
    return int(Decimal(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _scoped(qs, location_ids, field="location_id"):
    return qs if location_ids is None else qs.filter(**{f"{field}__in": location_ids})


def _local_date(dt) -> str:
    return timezone.localtime(dt).date().isoformat() if dt else ""


def _state(code: str) -> str:
    return f"{code}-{STATE_NAMES.get(code, '')}".strip("-") if code else ""


def _member_name(m) -> str:
    if m is None:
        return ""
    return (getattr(m.user, "name", "") or m.title or "").strip()


def period(month: str = "", quarter: str = "") -> tuple[date, date, str]:
    """'2026-10' -> October; '2026-Q3' -> Oct–Dec (Indian financial-year quarters: Q1 Apr–Jun ... Q4 Jan–Mar)."""
    if quarter:
        y, q = quarter.split("-Q")
        y, q = int(y), int(q)
        first_month = {1: 4, 2: 7, 3: 10, 4: 1}[q]
        year = y + 1 if q == 4 else y
        start = date(year, first_month, 1)
        end = (date(year + (first_month + 3 > 12), (first_month + 2) % 12 + 1, 1) - timedelta(days=1))
        return start, end, f"FY{y}-{str(y + 1)[2:]} Q{q}"
    today = timezone.localdate()
    y, m = (int(x) for x in month.split("-")) if month else (today.year, today.month)
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return start, end, start.strftime("%B %Y")


def fy_of(d: date) -> str:
    y = d.year if d.month >= 4 else d.year - 1
    return f"FY{y}-{str(y + 1)[2:]}"


# ---- who the business is ----------------------------------------------------------------------------------------------

def identity(start: date, end: date, label: str, location_ids=None) -> dict:
    from core.context import current_tenant_id
    from tenancy.models import Location, Tenant

    tenant = Tenant.objects.filter(id=current_tenant_id()).first()
    locs = list(_scoped(Location.objects.all(), location_ids, "id").order_by("name"))
    registered = [x for x in locs if x.gstin and x.gst_scheme != Location.GstScheme.UNREGISTERED]
    main = registered[0] if registered else (locs[0] if locs else None)

    def address(x) -> str:
        tail = " ".join(p for p in [STATE_NAMES.get(x.state_code, x.state_code), x.pincode] if p)
        return ", ".join(p for p in [x.address_line1, x.address_line2, x.city, tail] if p)

    today = timezone.localdate()
    to_date = start <= today < end
    as_at = min(end, today)
    schemes = {x.gst_scheme for x in registered}
    trade = tenant.name if tenant else ""
    return {
        "trade_name": trade,
        "legal_name": (tenant.legal_name if tenant else "") or trade,
        "legal_name_recorded": bool(tenant and tenant.legal_name),
        "gstin": main.gstin if main and main.gstin else "",
        "pan": main.gstin[2:12] if main and len(main.gstin or "") == 15 else "",
        "gstins": sorted({x.gstin for x in registered}),
        "scheme": (schemes.pop() if len(schemes) == 1 else ("mixed" if schemes else "unregistered")),
        "state": _state(main.state_code) if main else "",
        "address": address(main) if main else "",
        "outlets": [{"name": x.name, "code": x.code, "gstin": x.gstin, "scheme": x.gst_scheme,
                     "state": _state(x.state_code), "address": address(x)} for x in locs],
        "financial_year": fy_of(start),
        "period": f"{label} (month to date, up to {today:%d %b %Y})" if to_date and label else label,
        "start": start.isoformat(), "end": end.isoformat(), "as_at": as_at.isoformat(), "to_date": to_date,
        "prepared_on": today.isoformat(),
    }


# ---- tax arithmetic on bills and credit notes --------------------------------------------------------------------------

def _split(rows: list[dict], interstate: bool) -> list[dict]:
    """CGST/SGST/IGST per row, the way the bill worked it out: per rate, CGST = half the tax rounded half-up, SGST the
    rest (or IGST all of it), shared over that rate's rows in proportion to their tax."""
    by_bp = defaultdict(list)
    for r in rows:
        by_bp[r["bp"]].append(r)
    for group in by_bp.values():
        tax = sum(r["tax"] for r in group)
        cgst = 0 if interstate else _rnd(Decimal(tax) / 2)
        left = cgst
        for i, r in enumerate(group):
            r["igst"] = r["tax"] if interstate else 0
            share = left if i == len(group) - 1 else (_rnd(Decimal(cgst) * r["tax"] / tax) if tax else 0)
            share = min(share, left)
            r["cgst"] = 0 if interstate else share
            r["sgst"] = 0 if interstate else r["tax"] - share
            left -= share
    return rows


def _bill_rows(order) -> list[dict]:
    rows = [{"hsn": li.hsn_code or "", "name": li.name, "bp": li.tax_bp, "qty": li.qty, "taxable": li.taxable_paise,
             "tax": li.tax_paise} for li in order.lines.all()]
    return _split(rows, order.is_interstate)


def _credit_rows(refund, order) -> list[dict]:
    """What a credit note takes back, by HSN and rate. A full refund reverses the bill exactly; a refund of chosen
    lines reverses those lines; an amount alone is spread over the bill's lines by value."""
    lines = list(order.lines.all())
    if refund.amount_paise >= order.total_paise:
        rows = [{"hsn": li.hsn_code or "", "name": li.name, "bp": li.tax_bp, "qty": li.qty,
                 "taxable": li.taxable_paise, "tax": li.tax_paise} for li in lines]
        return _split(rows, order.is_interstate)
    by_id = {str(li.id): li for li in lines}
    parts = [(by_id[x["line_id"]], int(x["amount_paise"]), Decimal(str(x.get("qty") or 0)))
             for x in (refund.lines or []) if x.get("line_id") in by_id]
    if not parts or sum(a for _, a, _ in parts) != refund.amount_paise:
        total = sum(li.total_paise for li in lines) or 1
        parts, left = [], refund.amount_paise
        for i, li in enumerate(lines):
            share = left if i == len(lines) - 1 else min(_rnd(Decimal(refund.amount_paise) * li.total_paise / total), left)
            parts.append((li, share, Decimal(0)))
            left -= share
    rows = []
    for li, amount, qty in parts:
        tax = _rnd(Decimal(amount) * li.tax_bp / (10000 + li.tax_bp)) if li.tax_bp else 0
        rows.append({"hsn": li.hsn_code or "", "name": li.name, "bp": li.tax_bp, "qty": qty, "taxable": amount - tax,
                     "tax": tax})
    return _split(rows, order.is_interstate)


def _sum(rows, *keys) -> dict:
    return {k: sum(r[k] for r in rows) for k in keys}


def _no_itc_reason(taxable_by_code: dict) -> tuple[Decimal, str]:
    """Share of outward taxable value whose rate bars input tax credit, and why."""
    total = sum(taxable_by_code.values())
    barred, reasons = 0, []
    for (hsn, bp), taxable in taxable_by_code.items():
        for prefix, rule_bp, why in NO_ITC_RULES:
            if hsn.startswith(prefix) and bp == rule_bp:
                barred += taxable
                if why not in reasons:
                    reasons.append(why)
                break
    if not total:
        return Decimal(0), ""
    return Decimal(barred) / Decimal(total), " ".join(reasons)


def _composition_bp(hsn: str) -> int:
    if hsn.startswith("9963"):
        return COMPOSITION_BP["restaurant"]
    return COMPOSITION_BP["services"] if hsn.startswith("99") else COMPOSITION_BP["goods"]


# ---- the pack ---------------------------------------------------------------------------------------------------------

def gst_figures(start: date, end: date, location_ids=None) -> dict:
    """Outward supplies, credit notes, reverse charge and input tax credit for a period, for every return table."""
    from inventory.models import Purchase
    from sales.models import Order, Refund
    from tenancy.models import Location

    from .models import Expense

    s, e = _range(start, end)
    locs = {x.id: x for x in _scoped(Location.objects.all(), location_ids, "id")}
    paid = _scoped(Order.objects.filter(status=Order.Status.PAID, paid_at__gte=s, paid_at__lt=e), location_ids)
    orders = list(paid.select_related("location").prefetch_related("lines").order_by("paid_at", "bill_seq"))
    regular = [o for o in orders if o.seller_gstin and o.gst_scheme == "regular"]
    composition = [o for o in orders if o.seller_gstin and o.gst_scheme == "composition"]
    no_gst = [o for o in orders if not o.seller_gstin or o.gst_scheme not in ("regular", "composition")]

    # ---- GSTR-1 from the bills --------------------------------------------------------------------------------------
    b2b, b2cs, hsn = [], defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    nil_rated, taxable_by_code, igst_on_premises = defaultdict(int), defaultdict(int), []
    for o in regular:
        rows = _bill_rows(o)
        pos = o.place_of_supply or o.location.state_code
        for r in rows:
            taxable_by_code[(r["hsn"], r["bp"])] += r["taxable"]
            if r["bp"] == 0:
                nil_rated["inter" if o.is_interstate else "intra"] += r["taxable"]
                continue
            key = ("b2b" if o.buyer_gstin else "b2c", r["hsn"], r["bp"])
            h = hsn[key]
            h["qty"] += r["qty"] if not r["hsn"].startswith("99") else 0
            h["name"] = h["name"] or r["name"]
            for k in ("taxable", "tax", "cgst", "sgst", "igst"):
                h[k] += r[k]
            if not o.buyer_gstin:
                b = b2cs[(pos, r["bp"], o.is_interstate)]
                for k in ("taxable", "tax", "cgst", "sgst", "igst"):
                    b[k] += r[k]
        if o.is_interstate and any(r["hsn"].startswith("9963") for r in rows):
            igst_on_premises.append(o.bill_number)
        if o.buyer_gstin:
            for bp in sorted({r["bp"] for r in rows if r["bp"]}):
                part = _sum([r for r in rows if r["bp"] == bp], "taxable", "cgst", "sgst", "igst")
                b2b.append({"gstin": o.buyer_gstin, "buyer": o.customer_name, "bill": o.bill_number,
                            "date": _local_date(o.paid_at), "invoice_value_paise": o.total_paise,
                            "place_of_supply": _state(pos), "reverse_charge": "N", "invoice_type": "Regular B2B",
                            "rate_pct": bp / 100, "taxable_paise": part["taxable"], "igst_paise": part["igst"],
                            "cgst_paise": part["cgst"], "sgst_paise": part["sgst"], "total_paise": o.total_paise,
                            "seller_gstin": o.seller_gstin})

    # ---- credit notes -----------------------------------------------------------------------------------------------
    refunds = _scoped(Refund.objects.filter(status=Refund.Status.APPROVED, approved_at__gte=s, approved_at__lt=e)
                      .select_related("order__location").prefetch_related("order__lines"),
                      location_ids, field="order__location_id").order_by("approved_at", "credit_note_number")
    credit_notes, cdnr, cdnur = [], [], []
    cn_net = defaultdict(int)
    for rf in refunds:
        o = rf.order
        rows = _credit_rows(rf, o)
        t = _sum(rows, "taxable", "tax", "cgst", "sgst", "igst")
        pos = o.place_of_supply or o.location.state_code
        if o.status == Order.Status.VOID:
            treatment = "No effect: the bill it is against was cancelled"
        elif not o.seller_gstin or o.gst_scheme != "regular":
            treatment = "No GST effect: bill of supply / no GST charged"
        elif o.buyer_gstin:
            treatment = "CDNR (Table 9B, registered buyer)"
        elif o.is_interstate and o.total_paise > B2CL_LIMIT_PAISE:
            treatment = "CDNUR (Table 9B, inter-state B2C above Rs 1 lakh)"
        else:
            treatment = "Reduces B2CS (Table 7) for the same place of supply and rate"
        counts = treatment.startswith(("CDNR", "CDNUR", "Reduces"))
        row = {"credit_note": rf.credit_note_number, "date": _local_date(rf.approved_at),
               "against_bill": o.bill_number, "bill_date": _local_date(o.paid_at), "gstin": o.buyer_gstin,
               "buyer": o.customer_name, "place_of_supply": _state(pos), "reason": rf.reason,
               "refunded_by": rf.method, "amount_paise": rf.amount_paise, "taxable_paise": t["taxable"],
               "cgst_paise": t["cgst"], "sgst_paise": t["sgst"], "igst_paise": t["igst"], "treatment": treatment,
               "counted": counts}
        credit_notes.append(row)
        if not counts:
            continue
        for k in ("taxable", "tax", "cgst", "sgst", "igst"):
            cn_net[k] += t[k]
        for r in rows:
            if r["bp"] == 0:
                nil_rated["inter" if o.is_interstate else "intra"] -= r["taxable"]
                continue
            h = hsn[("b2b" if o.buyer_gstin else "b2c", r["hsn"], r["bp"])]
            for k in ("taxable", "tax", "cgst", "sgst", "igst"):
                h[k] -= r[k]
            h["qty"] -= r["qty"] if not r["hsn"].startswith("99") else 0
            taxable_by_code[(r["hsn"], r["bp"])] -= r["taxable"]
        if treatment.startswith("CDNR") or treatment.startswith("CDNUR"):
            for bp in sorted({r["bp"] for r in rows if r["bp"]}):
                part = _sum([r for r in rows if r["bp"] == bp], "taxable", "cgst", "sgst", "igst")
                (cdnr if treatment.startswith("CDNR") else cdnur).append({
                    "gstin": o.buyer_gstin, "buyer": o.customer_name, "note_number": rf.credit_note_number,
                    "note_date": _local_date(rf.approved_at), "note_type": "C", "place_of_supply": _state(pos),
                    "reverse_charge": "N", "note_supply_type": "Regular", "note_value_paise": rf.amount_paise,
                    "rate_pct": bp / 100, "taxable_paise": part["taxable"], "igst_paise": part["igst"],
                    "cgst_paise": part["cgst"], "sgst_paise": part["sgst"], "original_bill": o.bill_number,
                    "original_bill_date": _local_date(o.paid_at)})
        else:
            for r in rows:
                if r["bp"]:
                    b = b2cs[(pos, r["bp"], o.is_interstate)]
                    b["cn_taxable"] += r["taxable"]
                    for k in ("taxable", "tax", "cgst", "sgst", "igst"):
                        b[k] -= r[k]

    b2cs_rows = [{"type": "OE", "place_of_supply": _state(pos), "rate_pct": bp / 100,
                  "supply": "inter-state" if inter else "intra-state",
                  "taxable_before_credit_notes_paise": v["taxable"] + v["cn_taxable"],
                  "credit_notes_taxable_paise": v["cn_taxable"], "taxable_paise": v["taxable"],
                  "igst_paise": v["igst"], "cgst_paise": v["cgst"], "sgst_paise": v["sgst"], "tax_paise": v["tax"]}
                 for (pos, bp, inter), v in sorted(b2cs.items())]
    hsn_rows = [{"section": "B2B" if sec == "b2b" else "B2C", "hsn": code,
                 "description": SAC_NAMES.get(code, "") or ("" if code else v["name"]),
                 "uqc": "NA" if code.startswith("99") or not code else "NOS", "qty": float(v["qty"]),
                 "rate_pct": bp / 100, "taxable_paise": v["taxable"], "igst_paise": v["igst"],
                 "cgst_paise": v["cgst"], "sgst_paise": v["sgst"], "tax_paise": v["tax"],
                 "total_paise": v["taxable"] + v["tax"]}
                for (sec, code, bp), v in sorted(hsn.items())]

    gross = {k: sum(getattr(o, f"{k}_paise") for o in regular) for k in ("taxable", "cgst", "sgst", "igst", "total")}
    gross["tax"] = gross["cgst"] + gross["sgst"] + gross["igst"]
    net = {k: gross[k] - cn_net[k] for k in ("taxable", "tax", "cgst", "sgst", "igst")}

    # ---- inward: purchases, expenses, reverse charge, input tax credit ---------------------------------------------
    schemes = {x.gst_scheme for x in locs.values() if x.gstin}
    scheme = (schemes.pop() if len(schemes) == 1 else "regular" if "regular" in schemes else "unregistered") \
        if schemes else "unregistered"
    barred_share, barred_reason = _no_itc_reason(taxable_by_code)
    if scheme == "composition":
        barred_share, barred_reason = Decimal(1), COMPOSITION_REASON
    elif scheme == "unregistered":
        barred_share, barred_reason = Decimal(1), "Not registered for GST: no input tax credit."

    purchases = _scoped(Purchase.objects.filter(status=Purchase.Status.POSTED, invoice_date__gte=start,
                                                invoice_date__lte=end).select_related("supplier", "location"),
                        location_ids)
    expenses = _scoped(Expense.objects.filter(status=Expense.Status.APPROVED, spent_on__gte=start, spent_on__lte=end)
                       .select_related("category", "location"), location_ids)

    def itc_status(gst_paise: int, gstin: str) -> str:
        if not gst_paise:
            return "No GST charged"
        if not gstin:
            return "Not available: " + NO_GSTIN_REASON
        if barred_share >= 1:
            return "Ineligible: " + barred_reason.split(" (")[0].split(":")[0].lower() + " (no ITC)"
        if barred_share > 0:
            return f"Partly eligible ({float((1 - barred_share) * 100):.0f}%, common credit estimate)"
        return "Eligible, subject to GSTR-2B"

    purchase_rows = [{"date": p.invoice_date.isoformat(), "outlet": p.location.name,
                      "supplier": p.supplier.name if p.supplier_id else "",
                      "gstin": p.supplier.gstin if p.supplier_id else "",
                      "supplier_registered": "Yes" if p.supplier_id and p.supplier.gstin else "No",
                      "invoice": p.invoice_number, "taxable_paise": p.subtotal_paise, "gst_paise": p.gst_paise,
                      "total_paise": p.total_paise, "reverse_charge": "N",
                      "itc": itc_status(p.gst_paise, p.supplier.gstin if p.supplier_id else "")}
                     for p in purchases.order_by("invoice_date", "invoice_number")]
    all_expenses = list(expenses.order_by("spent_on", "created_at"))
    rcm_rows, expense_rows, salary_rows = [], [], []
    for x in all_expenses:
        loc = x.location
        if x.source == Expense.Source.PURCHASE:
            continue  # the same invoice is in the purchase register
        row = {"date": x.spent_on.isoformat(), "outlet": loc.name, "group": x.category.main if x.category_id else "",
               "category": x.category.name if x.category_id else "", "kind": x.kind, "vendor": x.vendor,
               "gstin": x.vendor_gstin, "bill": x.bill_number, "amount_paise": x.amount_paise,
               "gst_paise": x.gst_paise, "paid_by": x.paid_by, "source": x.source, "note": x.note}
        if x.source == Expense.Source.PAYROLL or (x.category_id and x.category.main == "salaries"):
            salary_rows.append({"date": row["date"], "outlet": loc.name, "employee": x.vendor or x.note,
                                "amount_paise": x.amount_paise, "paid_by": x.paid_by, "pay_month": x.source_ref.split(":")[-1],
                                "note": x.note})
            continue
        rcm = (x.category_id and x.category.main == "rent" and not x.vendor_gstin and loc.gstin
               and x.spent_on >= RCM_RENT_FROM
               and (loc.gst_scheme == "regular" or (loc.gst_scheme == "composition"
                                                    and x.spent_on < RCM_RENT_COMPOSITION_OUT_FROM)))
        row["reverse_charge"] = "Y" if rcm else "N"
        row["itc"] = ("Reverse charge at 18%: see 08-reverse-charge.csv" if rcm
                      else itc_status(x.gst_paise, x.vendor_gstin))
        expense_rows.append(row)
        if rcm:
            value = x.amount_paise - x.gst_paise
            half = _rnd(Decimal(value) * RCM_RENT_BP / 2 / 10000)
            rcm_rows.append({"date": row["date"], "outlet": loc.name, "outlet_gstin": loc.gstin,
                             "supplier": x.vendor or "Landlord (unregistered)", "supplier_gstin": "",
                             "service": "Renting of commercial property (SAC 997212)",
                             "taxable_paise": value, "rate_pct": RCM_RENT_BP / 100, "igst_paise": 0,
                             "cgst_paise": half, "sgst_paise": half, "tax_paise": 2 * half,
                             "how_paid": "Cash ledger only (s.49(4)); no ITC set-off",
                             "documents": "Self-invoice (s.31(3)(f), rule 47A: within 30 days) and payment "
                                          "voucher (s.31(3)(g))",
                             "itc_on_it": "Ineligible: " + barred_reason.split(":")[0] if barred_share >= 1
                             else "Eligible in the month paid"})
    rcm_tax = sum(r["tax_paise"] for r in rcm_rows)
    rcm_t = _sum([{k.replace("_paise", ""): r[k] for k in ("taxable_paise", "cgst_paise", "sgst_paise",
                                                           "igst_paise", "tax_paise")} for r in rcm_rows],
                 "taxable", "cgst", "sgst", "igst", "tax")
    itc_purchases = sum(r["gst_paise"] for r in purchase_rows if r["gstin"])
    itc_expenses = sum(r["gst_paise"] for r in expense_rows if r["gstin"])
    gst_no_gstin = (sum(r["gst_paise"] for r in purchase_rows if not r["gstin"])
                    + sum(r["gst_paise"] for r in expense_rows if not r["gstin"]))
    available = itc_purchases + itc_expenses + rcm_tax
    eligible = _rnd(Decimal(available) * (1 - barred_share)) if barred_share < 1 else 0
    ineligible = available - eligible

    composition_tax = None
    if scheme == "composition":
        turnover = defaultdict(int)
        for o in composition:
            for li in o.lines.all():
                turnover[_composition_bp(li.hsn_code or "")] += li.total_paise
        gross_t, refunded = sum(turnover.values()), sum(o.refunded_paise for o in composition)
        tax = sum(_rnd(Decimal(v) * bp / 10000) for bp, v in turnover.items())
        composition_tax = {"turnover_paise": gross_t - refunded,
                           "rates": [{"rate_pct": bp / 100, "turnover_paise": v} for bp, v in sorted(turnover.items())],
                           "tax_paise": _rnd(Decimal(tax) * (gross_t - refunded) / gross_t) if gross_t else 0,
                           "return": "CMP-08 every quarter; GSTR-4 for the year. No GSTR-1 or GSTR-3B."}
    output_payable = max(net["tax"] - eligible, 0) if scheme == "regular" else 0
    carry_forward = max(eligible - net["tax"], 0) if scheme == "regular" else 0
    if scheme == "composition":
        payable = (composition_tax["tax_paise"] if composition_tax else 0) + rcm_tax
    elif scheme == "regular":
        payable = output_payable + rcm_tax
    else:
        payable = 0

    return {
        "scheme": scheme, "orders": orders, "regular": regular, "composition_bills": composition, "no_gst": no_gst,
        "b2b": b2b, "b2cs": b2cs_rows, "hsn": hsn_rows, "credit_notes": credit_notes, "cdnr": cdnr, "cdnur": cdnur,
        "nil_rated": dict(nil_rated), "gross": gross, "cn": dict(cn_net), "net": net,
        "igst_on_premises": igst_on_premises,
        "purchase_rows": purchase_rows, "expense_rows": expense_rows, "salary_rows": salary_rows,
        "rcm_rows": rcm_rows, "rcm": rcm_t, "all_expenses": all_expenses,
        "itc": {"purchases_paise": itc_purchases, "expenses_paise": itc_expenses, "rcm_paise": rcm_tax,
                "available_paise": available, "eligible_paise": eligible, "ineligible_paise": ineligible,
                "no_gstin_gst_paise": gst_no_gstin, "barred_share": float(barred_share), "reason": barred_reason},
        "composition": composition_tax,
        "payable": {"output_after_itc_paise": output_payable, "rcm_cash_paise": rcm_tax,
                    "net_cash_paise": payable, "itc_carried_forward_paise": carry_forward},
    }


def build(start: date, end: date, location_ids=None, label: str = "") -> dict:
    from customers.models import Customer, KhataEntry
    from inventory.models import Movement, Purchase, StockItem, Supplier
    from sales.models import CashShift, Order, Payment, Refund

    from .models import Expense

    label = label or period(f"{start:%Y-%m}")[2]
    who = identity(start, end, label, location_ids)
    as_at = date.fromisoformat(who["as_at"])
    s, e = _range(start, end)
    as_at_end = _range(as_at, as_at)[1]
    g = gst_figures(start, end, location_ids)
    orders = g["orders"]

    # ---- documents issued (GSTR-1 Table 13) -------------------------------------------------------------------------
    bills = list(_scoped(Order.objects.filter(paid_at__gte=s, paid_at__lt=e).exclude(bill_number=""), location_ids)
                 .select_related("location", "voided_by__user").order_by("bill_seq"))
    series = defaultdict(list)
    for o in bills:
        series[o.bill_number.rsplit("/", 1)[0] + "/"].append(o)
    doc_rows = []
    for prefix, items in sorted(series.items()):
        items.sort(key=lambda o: o.bill_seq or 0)
        n, cancelled = len(items), sum(1 for o in items if o.status == Order.Status.VOID)
        span = (items[-1].bill_seq or 0) - (items[0].bill_seq or 0) + 1
        doc_rows.append({"nature": "Invoices for outward supply", "series": prefix, "from": items[0].bill_number,
                         "to": items[-1].bill_number, "total": n, "cancelled": cancelled, "net_issued": n - cancelled,
                         "missing_numbers": max(span - n, 0)})
    cn_series = defaultdict(list)
    for cn in g["credit_notes"]:
        if cn["credit_note"]:
            cn_series[cn["credit_note"].rsplit("/", 1)[0] + "/"].append(cn)
    for prefix, items in sorted(cn_series.items()):
        items.sort(key=lambda c: c["credit_note"])
        cancelled = sum(1 for c in items if not c["counted"])
        doc_rows.append({"nature": "Credit note", "series": prefix, "from": items[0]["credit_note"],
                         "to": items[-1]["credit_note"], "total": len(items), "cancelled": cancelled,
                         "net_issued": len(items) - cancelled, "missing_numbers": 0})
    cancelled_bills = [{"bill": o.bill_number, "issued": timezone.localtime(o.paid_at).strftime("%Y-%m-%d %H:%M"),
                        "outlet": o.location.name, "total_paise": o.total_paise,
                        "cancelled": timezone.localtime(o.voided_at).strftime("%Y-%m-%d %H:%M") if o.voided_at else "",
                        "cancelled_by": _member_name(o.voided_by), "reason": o.void_reason}
                       for o in bills if o.status == Order.Status.VOID]

    # ---- receipts by payment mode, reconciled to sales -------------------------------------------------------------
    paid_ids = [o.id for o in orders]
    on_bills = {r["method"]: (r["s"] or 0, r["n"]) for r in Payment.objects.filter(order_id__in=paid_ids)
                .values("method").annotate(s=Sum("amount_paise"), n=Count("id"))}
    refunds_out = {r["method"]: r["s"] or 0 for r in _scoped(
        Refund.objects.filter(status=Refund.Status.APPROVED, approved_at__gte=s, approved_at__lt=e),
        location_ids, field="order__location_id").values("method").annotate(s=Sum("amount_paise"))}
    collected = {r["method"] or "other": -(r["s"] or 0) for r in KhataEntry.objects.filter(
        kind=KhataEntry.Kind.PAYMENT, created_at__gte=s, created_at__lt=e).values("method").annotate(s=Sum("amount_paise"))}
    receipts = []
    for m in ["cash", "upi", "card", "other", "udhaar"]:
        b, n = on_bills.get(m, (0, 0))
        row = {"mode": "Udhaar (credit sale, not money received)" if m == "udhaar" else m.upper() if m != "other"
               else "Other", "payments": n, "on_bills_paise": b,
               "udhaar_collected_paise": 0 if m == "udhaar" else collected.get(m, 0),
               "refunds_paid_paise": refunds_out.get(m, 0)}
        row["net_paise"] = (0 if m == "udhaar" else b + row["udhaar_collected_paise"]) - row["refunds_paid_paise"]
        receipts.append(row)
    sales_total = sum(o.total_paise for o in orders)
    on_bills_total = sum(v[0] for v in on_bills.values())
    split_bills = sum(1 for o in Order.objects.filter(id__in=paid_ids).annotate(n=Count("payments")).filter(n__gt=1)
                      .values_list("id", flat=True))

    # ---- cash book ----------------------------------------------------------------------------------------------------
    shifts = list(_scoped(CashShift.objects.filter(closed_at__gte=s, closed_at__lt=e).select_related("location"),
                          location_ids).order_by("closed_at"))
    cash_in = {r["shift_id"]: r["s"] for r in Payment.objects.filter(
        shift_id__in=[c.id for c in shifts], method="cash", order__status=Order.Status.PAID)
        .values("shift_id").annotate(s=Sum("amount_paise"))}
    cash_back = {r["shift_id"]: r["s"] for r in Refund.objects.filter(
        shift_id__in=[c.id for c in shifts], method="cash", status=Refund.Status.APPROVED)
        .values("shift_id").annotate(s=Sum("amount_paise"))}
    petty = {r["shift_id"]: r["s"] for r in Expense.objects.filter(
        shift_id__in=[c.id for c in shifts], kind=Expense.Kind.PETTY, status=Expense.Status.APPROVED)
        .values("shift_id").annotate(s=Sum("amount_paise"))}
    cash_book = [{"date": timezone.localtime(c.closed_at).date().isoformat(), "outlet": c.location.name,
                  "opening_float_paise": c.opening_float_paise, "cash_sales_paise": cash_in.get(c.id, 0),
                  "cash_refunds_paise": cash_back.get(c.id, 0), "petty_cash_paise": petty.get(c.id, 0),
                  "expected_paise": c.expected_paise, "counted_paise": c.counted_paise,
                  "difference_paise": (c.counted_paise - c.expected_paise)
                  if c.counted_paise is not None and c.expected_paise is not None else None, "note": c.note}
                 for c in shifts]

    # ---- who owes the business (udhaar), as at the end of the period ------------------------------------------------
    def khata_when(k):  # a credit sale counts from its bill's date; everything else from when it was entered
        return k.order.paid_at if k.kind == KhataEntry.Kind.BILL and k.order_id and k.order.paid_at else k.created_at

    all_khata = sorted(KhataEntry.objects.select_related("order"), key=khata_when)
    khata = defaultdict(list)
    for k in all_khata:
        if khata_when(k) < as_at_end:
            khata[k.customer_id].append(k)
    customers = {c.id: c for c in Customer.objects.filter(id__in=list(khata))}
    owed_to_us = []
    for cid, entries in khata.items():
        bal = sum(x.amount_paise for x in entries)
        if bal <= 0:
            continue
        paid_back = -sum(x.amount_paise for x in entries if x.amount_paise < 0)
        since = None
        for x in (x for x in entries if x.amount_paise > 0):
            if paid_back >= x.amount_paise:
                paid_back -= x.amount_paise
                continue
            since = timezone.localtime(khata_when(x)).date()
            break
        c = customers.get(cid)
        owed_to_us.append({"customer": (c.name if c else "") or "Customer", "phone": (c.phone[-4:] if c else "").rjust(10, "•"),
                           "balance_paise": bal, "oldest_unpaid": since.isoformat() if since else "",
                           "days_outstanding": (as_at - since).days if since else 0})
    owed_to_us.sort(key=lambda r: -r["balance_paise"])
    customers.update({c.id: c for c in Customer.objects.filter(id__in={k.customer_id for k in all_khata})})
    udhaar_ledger = [{"date": timezone.localtime(khata_when(k)).strftime("%Y-%m-%d"),
                      "customer": (customers[k.customer_id].name if k.customer_id in customers else "") or "Customer",
                      "kind": k.kind, "bill": k.order.bill_number if k.order_id else "", "method": k.method,
                      "amount_paise": k.amount_paise}
                     for k in all_khata if s <= khata_when(k) < e]

    # ---- whom the business owes (suppliers), as at the end of the period, with ageing ------------------------------
    reversed_ids = set(Purchase.objects.filter(status=Purchase.Status.REVERSED).values_list("id", flat=True))
    owed_by_us, advances = [], []
    for sup in Supplier.objects.all().order_by("name"):
        entries = [x for x in sup.entries.filter(on__lte=as_at).order_by("on", "created_at")
                   if x.purchase_id not in reversed_ids]
        if not entries:
            continue
        bal = sum(x.amount_paise for x in entries)
        if bal < 0:
            advances.append({"supplier": sup.name, "gstin": sup.gstin, "advance_paise": -bal})
            continue
        if bal == 0:
            continue
        paid_back = -sum(x.amount_paise for x in entries if x.amount_paise < 0)
        buckets = {"not_due_paise": 0, "overdue_1_30_paise": 0, "overdue_31_60_paise": 0, "overdue_over_60_paise": 0}
        oldest_due = None
        for x in (x for x in entries if x.amount_paise > 0):
            left = x.amount_paise - min(paid_back, x.amount_paise)
            paid_back -= x.amount_paise - left
            if left <= 0:
                continue
            due = x.on + timedelta(days=sup.credit_days)
            oldest_due = oldest_due or due
            late = (as_at - due).days
            key = ("not_due_paise" if late <= 0 else "overdue_1_30_paise" if late <= 30
                   else "overdue_31_60_paise" if late <= 60 else "overdue_over_60_paise")
            buckets[key] += left
        owed_by_us.append({"supplier": sup.name, "gstin": sup.gstin, "credit_days": sup.credit_days,
                           "balance_paise": bal, **buckets,
                           "oldest_due_on": oldest_due.isoformat() if oldest_due else "",
                           "overdue_days": max((as_at - oldest_due).days, 0) if oldest_due else 0})
    owed_by_us.sort(key=lambda r: -r["balance_paise"])

    # ---- stock: opening and closing, at the last purchase cost on or before each date ------------------------------
    def stock_at(moment) -> dict:
        qty = {r["stock_item_id"]: r["q"] for r in _scoped(Movement.objects.filter(at__lt=moment), location_ids)
               .values("stock_item_id").annotate(q=Sum("qty"))}
        costs = {}
        for m in _scoped(Movement.objects.filter(at__lt=moment, kind="purchase", unit_cost_paise__isnull=False),
                         location_ids).order_by("stock_item_id", "-at").values("stock_item_id", "unit_cost_paise"):
            costs.setdefault(m["stock_item_id"], m["unit_cost_paise"])
        return {k: (q, costs.get(k)) for k, q in qty.items()}

    opening, closing = stock_at(s), stock_at(as_at_end)
    stock_rows = []
    for item in StockItem.objects.filter(id__in=set(opening) | set(closing)).order_by("group", "name"):
        oq, oc = opening.get(item.id, (Decimal(0), None))
        cq, cc = closing.get(item.id, (Decimal(0), None))
        if not oq and not cq:
            continue
        stock_rows.append({"item": item.name, "group": item.group, "unit": item.unit,
                           "opening_qty": float(oq), "opening_value_paise": _rnd(max(oq, 0) * (oc or 0)),
                           "closing_qty": float(cq), "unit_cost_paise": _rnd(cc or 0),
                           "closing_value_paise": _rnd(max(cq, 0) * (cc or 0)),
                           "note": "Negative quantity: check counts" if cq < 0 else ("No purchase cost yet" if cc is None
                                                                                     else "")})

    # ---- profit and loss (each month in the period), with the corrections a CA makes -------------------------------
    from .services import profit_and_loss

    months, d = [], date(start.year, start.month, 1)
    while d <= end:
        m_end = min(date(d.year + (d.month == 12), d.month % 12 + 1, 1) - timedelta(days=1), end)
        pl = profit_and_loss(d.year, d.month, location_ids)
        mg = g if (d == start and m_end == end) else gst_figures(d, m_end, location_ids)
        gst_cost = (sum(r["gst_paise"] for r in mg["purchase_rows"]) + sum(r["gst_paise"] for r in mg["expense_rows"])
                    + mg["itc"]["rcm_paise"] - mg["itc"]["eligible_paise"])
        cn_taxable = mg["cn"].get("taxable", 0)
        pl.update({"credit_notes_taxable_paise": cn_taxable, "gst_not_claimable_paise": gst_cost,
                   "adjusted_net_profit_paise": pl["net_profit_paise"] - cn_taxable - gst_cost})
        months.append(pl)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)

    # ---- expense totals that agree with each other and with profit and loss ----------------------------------------
    approved_all = g["all_expenses"]
    from_purchases = [x for x in approved_all if x.source == Expense.Source.PURCHASE]
    reconciliation = [
        {"line": "Other expenses (12-expense-register.csv)", "rows": len(g["expense_rows"]),
         "total_paise": sum(r["amount_paise"] for r in g["expense_rows"]),
         "gst_paise": sum(r["gst_paise"] for r in g["expense_rows"])},
        {"line": "Stock purchases (11-purchase-register.csv)", "rows": len(g["purchase_rows"]),
         "total_paise": sum(r["total_paise"] for r in g["purchase_rows"]),
         "gst_paise": sum(r["gst_paise"] for r in g["purchase_rows"])},
        {"line": "Salaries (13-salary-register.csv)", "rows": len(g["salary_rows"]),
         "total_paise": sum(r["amount_paise"] for r in g["salary_rows"]), "gst_paise": 0},
    ]
    reconciliation.append({"line": "Total of the three registers", "rows": sum(r["rows"] for r in reconciliation),
                           "total_paise": sum(r["total_paise"] for r in reconciliation),
                           "gst_paise": sum(r["gst_paise"] for r in reconciliation)})
    expenses_module = {"rows": len(approved_all) - len(from_purchases) + len(g["purchase_rows"]),
                       "total_paise": sum(x.amount_paise for x in approved_all if x.source != Expense.Source.PURCHASE)
                       + sum(r["total_paise"] for r in g["purchase_rows"])}
    reconciliation.append({"line": "Approved expenses in Vidhura (each purchase counted once)",
                           "rows": expenses_module["rows"], "total_paise": expenses_module["total_paise"],
                           "gst_paise": sum(x.gst_paise for x in approved_all if x.source != Expense.Source.PURCHASE)
                           + sum(r["gst_paise"] for r in g["purchase_rows"])})
    for r in reconciliation:
        r["before_gst_paise"] = r["total_paise"] - r["gst_paise"]
    double_entries = len(from_purchases)

    # ---- checks a CA would raise -------------------------------------------------------------------------------------
    checks = []

    def check(level, text):
        checks.append({"level": level, "text": text})

    if who["to_date"]:
        check("info", f"Month to date: figures run to {as_at:%d %b %Y}; the period is not closed.")
    if not who["legal_name_recorded"]:
        check("warning", "Legal name is not recorded in Settings; the trade name is shown in its place.")
    for o in who["outlets"]:
        if not o["gstin"] and o["scheme"] != "unregistered":
            check("info", f"{o['name']} has no GSTIN on file. Outlets in the same state come under the same "
                          "registration; add it as an additional place of business before it bills.")
    if g["no_gst"]:
        check("warning", f"{len(g['no_gst'])} paid bills carry no GSTIN of the seller and are left out of GSTR-1.")
    for bill in g["igst_on_premises"]:
        check("error", f"{bill}: IGST charged on a restaurant service. Place of supply is where the service is "
                       "performed (s.12(4) IGST Act), so it should be CGST + SGST.")
    for cn in g["credit_notes"]:
        if not cn["counted"]:
            check("warning", f"{cn['credit_note']} is against {cn['against_bill']}, which was cancelled. It is left "
                             "out of the tax figures and shown as cancelled in Table 13.")
    for row in doc_rows:
        if row["missing_numbers"]:
            check("error", f"{row['series']}: {row['missing_numbers']} numbers missing between {row['from']} and "
                           f"{row['to']}.")
    no_gstin = [r for r in g["purchase_rows"] + g["expense_rows"] if r["gst_paise"] and not r["gstin"]]
    if no_gstin:
        check("info", f"{len(no_gstin)} bills show GST but no supplier GSTIN (Rs {_r(sum(r['gst_paise'] for r in no_gstin))}"
                      "). They cannot match GSTR-2B; ask the supplier for a proper tax invoice.")
    if g["rcm_rows"]:
        check("info", f"Reverse charge on rent: Rs {_r(g['rcm']['tax'])}. Issue a self-invoice and payment voucher; "
                      "pay it in cash.")
    pending = _scoped(Expense.objects.filter(status=Expense.Status.PENDING, spent_on__gte=start, spent_on__lte=end),
                      location_ids).aggregate(n=Count("id"), s=Sum("amount_paise"))
    if pending["n"]:
        check("info", f"{pending['n']} expense claims (Rs {_r(pending['s'])}) wait for approval and are not in the "
                      "registers.")
    if on_bills_total != sales_total:
        check("error", f"Receipts on bills (Rs {_r(on_bills_total)}) do not add up to sales (Rs {_r(sales_total)}).")
    if any(r["closing_qty"] < 0 for r in stock_rows):
        check("warning", "Some stock items show a negative closing quantity; closing stock needs a count.")
    if advances:
        check("info", "Advances paid to suppliers: " + ", ".join(f"{a['supplier']} Rs {_r(a['advance_paise'])}"
                                                                   for a in advances) + ".")

    net, gross, cn = g["net"], g["gross"], g["cn"]
    itc = g["itc"]
    outlets = {o.location.name for o in orders}
    return {
        "start": start.isoformat(), "end": end.isoformat(), "identity": who,
        "gstr1": {"b2b": g["b2b"], "b2b_count": len({r["bill"] for r in g["b2b"]}), "b2cs": g["b2cs"],
                  "hsn": g["hsn"], "credit_notes": g["credit_notes"], "cdnr": g["cdnr"], "cdnur": g["cdnur"],
                  "nil_rated_paise": g["nil_rated"],
                  "documents": {"first": bills[0].bill_number if bills else None,
                                "last": bills[-1].bill_number if bills else None, "issued": len(bills),
                                "cancelled": len(cancelled_bills)},
                  "documents_table": doc_rows, "cancelled_bills": cancelled_bills,
                  "totals": {"bills": len(g["regular"]), "taxable_paise": gross["taxable"], "cgst_paise": gross["cgst"],
                             "sgst_paise": gross["sgst"], "igst_paise": gross["igst"], "total_paise": gross["total"]},
                  "net_totals": {"taxable_paise": net["taxable"], "cgst_paise": net["cgst"], "sgst_paise": net["sgst"],
                                 "igst_paise": net["igst"], "tax_paise": net["tax"]}},
        "gstr3b": {
            "scheme": g["scheme"],
            "outward_taxable_paise": net["taxable"], "output_tax_gross_paise": gross["tax"],
            "credit_note_tax_paise": cn.get("tax", 0), "output_tax_paise": net["tax"],
            "output": {"taxable_paise": net["taxable"], "igst_paise": net["igst"], "cgst_paise": net["cgst"],
                       "sgst_paise": net["sgst"]},
            "credit_notes_paise": sum(c["amount_paise"] for c in g["credit_notes"] if c["counted"]),
            "rcm": {"taxable_paise": g["rcm"]["taxable"], "igst_paise": g["rcm"]["igst"],
                    "cgst_paise": g["rcm"]["cgst"], "sgst_paise": g["rcm"]["sgst"], "tax_paise": g["rcm"]["tax"]},
            "itc_purchases_paise": itc["purchases_paise"], "itc_expenses_paise": itc["expenses_paise"],
            "itc_rcm_paise": itc["rcm_paise"], "itc_available_paise": itc["available_paise"],
            "itc_ineligible_paise": itc["ineligible_paise"], "itc_total_paise": itc["eligible_paise"],
            "itc_reason": itc["reason"], "gst_without_supplier_gstin_paise": itc["no_gstin_gst_paise"],
            "output_after_itc_paise": g["payable"]["output_after_itc_paise"],
            "rcm_cash_paise": g["payable"]["rcm_cash_paise"],
            "itc_carried_forward_paise": g["payable"]["itc_carried_forward_paise"],
            "net_payable_paise": g["payable"]["net_cash_paise"],
            "composition": g["composition"],
            "note": ("Output tax is net of credit notes. " + (
                "Input tax credit is not set off: " + itc["reason"] if itc["barred_share"] >= 1 and itc["available_paise"]
                else "Input tax credit counts only bills with the supplier's GSTIN; check it against GSTR-2B. ")
                + (" Reverse charge on rent is paid in cash." if g["rcm_rows"] else "")).strip(),
        },
        "receipts": {"rows": receipts, "sales_total_paise": sales_total, "on_bills_total_paise": on_bills_total,
                     "reconciles": on_bills_total == sales_total, "split_bills": split_bills,
                     "note": "Udhaar collections are business-wide." if location_ids is not None else ""},
        "registers": {"sales": {"rows": len(orders), "total_paise": sales_total},
                      "purchases": {"rows": len(g["purchase_rows"]),
                                    "total_paise": sum(r["total_paise"] for r in g["purchase_rows"])},
                      "expenses": {"rows": len(g["expense_rows"]),
                                   "total_paise": sum(r["amount_paise"] for r in g["expense_rows"])},
                      "salaries": {"rows": len(g["salary_rows"]),
                                   "total_paise": sum(r["amount_paise"] for r in g["salary_rows"])},
                      "rcm": {"rows": len(g["rcm_rows"]), "total_paise": g["rcm"]["tax"]},
                      "cash_book": {"rows": len(cash_book)},
                      "purchase_expenses_not_repeated": double_entries},
        "reconciliation": reconciliation,
        "as_at": as_at.isoformat(),
        "receivables_paise": sum(r["balance_paise"] for r in owed_to_us), "receivables": owed_to_us,
        "payables_paise": sum(r["balance_paise"] for r in owed_by_us), "payables": owed_by_us,
        "supplier_advances_paise": sum(a["advance_paise"] for a in advances),
        "stock": {"opening_paise": sum(r["opening_value_paise"] for r in stock_rows),
                  "closing_paise": sum(r["closing_value_paise"] for r in stock_rows), "items": len(stock_rows),
                  "basis": "Quantity from the stock ledger; value at the last purchase cost (before GST) on or before "
                           "the date. Lower of cost and net realisable value is for the accountant to apply."},
        "profit_and_loss": months,
        "checks": checks,
        "outlets_with_sales": sorted(outlets),
        "_rows": {"purchases": g["purchase_rows"], "expenses": g["expense_rows"], "salaries": g["salary_rows"],
                  "cash_book": cash_book, "rcm": g["rcm_rows"], "udhaar_ledger": udhaar_ledger,
                  "advances": advances, "stock": stock_rows},
    }


# ---- the ZIP ----------------------------------------------------------------------------------------------------------

def _csv(rows: list[dict]) -> str:
    if not rows:
        return "No entries in this period\n"
    buf = io.StringIO()
    keys = list(rows[0].keys())
    w = csv.writer(buf)
    w.writerow([k.replace("_paise", " (Rs)").replace("_", " ").title() for k in keys])
    for r in rows:
        w.writerow([_r(r[k]) if k.endswith("_paise") and r[k] is not None else ("" if r[k] is None else r[k])
                    for k in keys])
    return buf.getvalue()


def _table(rows: list[list]) -> str:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue()


def _summary(data: dict) -> str:
    who, g3, g1 = data["identity"], data["gstr3b"], data["gstr1"]
    rows = [["Section", "Item", "Value"],
            ["Business", "Legal name", who["legal_name"] + ("" if who["legal_name_recorded"] else " (trade name; legal name not recorded)")],
            ["Business", "Trade name", who["trade_name"]],
            ["Business", "GSTIN", who["gstin"] or "Not registered"],
            ["Business", "PAN (from GSTIN)", who["pan"]],
            ["Business", "GST scheme", who["scheme"]],
            ["Business", "Principal place of business", who["address"]],
            ["Business", "State", who["state"]],
            ["Period", "Financial year", who["financial_year"]],
            ["Period", "Return period", who["period"]],
            ["Period", "From", who["start"]], ["Period", "To", who["end"]],
            ["Period", "Dues and stock as at", who["as_at"]],
            ["Period", "Prepared on", who["prepared_on"]]]
    for o in who["outlets"]:
        rows.append(["Outlet", o["name"], f"{o['gstin'] or 'no GSTIN'} | {o['scheme']} | {o['address']}"])
    money = lambda p: _r(p)  # noqa: E731
    if g3["scheme"] == "composition" and g3["composition"]:
        c = g3["composition"]
        rows += [["Composition", "Turnover (net of refunds)", money(c["turnover_paise"])],
                 ["Composition", "Tax on turnover", money(c["tax_paise"])],
                 ["Composition", "Returns", c["return"]]]
    else:
        o, r = g3["output"], g3["rcm"]
        rows += [["GSTR-3B 3.1(a)", "Outward taxable supplies, net of credit notes: taxable value", money(o["taxable_paise"])],
                 ["GSTR-3B 3.1(a)", "IGST", money(o["igst_paise"])],
                 ["GSTR-3B 3.1(a)", "CGST", money(o["cgst_paise"])],
                 ["GSTR-3B 3.1(a)", "SGST", money(o["sgst_paise"])],
                 ["GSTR-3B 3.1(a)", "Output tax on bills before credit notes", money(g3["output_tax_gross_paise"])],
                 ["GSTR-3B 3.1(a)", "Less: tax on credit notes", money(g3["credit_note_tax_paise"])],
                 ["GSTR-3B 3.1(c)", "Nil-rated / exempt outward (taxable value)",
                  money(sum(g1["nil_rated_paise"].values()))],
                 ["GSTR-3B 3.1(d)", "Inward supplies under reverse charge: taxable value", money(r["taxable_paise"])],
                 ["GSTR-3B 3.1(d)", "CGST", money(r["cgst_paise"])],
                 ["GSTR-3B 3.1(d)", "SGST", money(r["sgst_paise"])],
                 ["GSTR-3B 3.1(d)", "IGST", money(r["igst_paise"])],
                 ["GSTR-3B 4(A)(3)", "ITC on inward supplies under reverse charge", money(g3["itc_rcm_paise"])],
                 ["GSTR-3B 4(A)(5)", "ITC on bills with supplier GSTIN: purchases", money(g3["itc_purchases_paise"])],
                 ["GSTR-3B 4(A)(5)", "ITC on bills with supplier GSTIN: expenses", money(g3["itc_expenses_paise"])],
                 ["GSTR-3B 4", "ITC not available / to be reversed (CA to place in 4(B) or 4(D))",
                  money(g3["itc_ineligible_paise"])],
                 ["GSTR-3B 4", "Why", g3["itc_reason"] or "-"],
                 ["GSTR-3B 4(C)", "Net ITC used", money(g3["itc_total_paise"])],
                 ["Not credit", "GST on bills without supplier GSTIN (cost)", money(g3["gst_without_supplier_gstin_paise"])],
                 ["GSTR-3B 6.1", "Output tax payable after ITC (cash)", money(g3["output_after_itc_paise"])],
                 ["GSTR-3B 6.1", "Reverse charge payable (cash only)", money(g3["rcm_cash_paise"])],
                 ["GSTR-3B 6.1", "ITC carried forward", money(g3["itc_carried_forward_paise"])]]
    rows += [["Payable", "Net GST payable in cash (estimate)", money(g3["net_payable_paise"])],
             ["GSTR-1", "Bills (paid)", g1["totals"]["bills"]],
             ["GSTR-1", "B2B invoices", g1["b2b_count"]],
             ["GSTR-1", "Credit notes", len(g1["credit_notes"])],
             ["Receipts", "Sales total (bills)", money(data["receipts"]["sales_total_paise"])],
             ["Receipts", "Payments recorded on bills", money(data["receipts"]["on_bills_total_paise"])],
             ["Receipts", "Reconciles", "Yes" if data["receipts"]["reconciles"] else "No"]]
    for r in data["receipts"]["rows"]:
        rows.append(["Receipts", r["mode"], money(r["on_bills_paise"])])
    rows += [["As at " + data["as_at"], "Customers owe (udhaar)", money(data["receivables_paise"])],
             ["As at " + data["as_at"], "Owed to suppliers", money(data["payables_paise"])],
             ["As at " + data["as_at"], "Advances to suppliers", money(data["supplier_advances_paise"])],
             ["As at " + data["as_at"], "Closing stock (at cost)", money(data["stock"]["closing_paise"])],
             ["Opening " + data["start"], "Opening stock (at cost)", money(data["stock"]["opening_paise"])]]
    for c in data["checks"]:
        rows.append(["Check (" + c["level"] + ")", "", c["text"]])
    return _table(rows)


FILES = [
    ("00-summary-gstr3b.csv", "Business identity, period, GSTR-3B figures, payable, receipts, dues and checks"),
    ("01-gstr1-b2b-invoices.csv", "GSTR-1 Table 4A: B2B invoices, one row per invoice and rate"),
    ("02-gstr1-b2c-summary.csv", "GSTR-1 Table 7: B2C (small) by place of supply and rate, net of B2C credit notes"),
    ("03-gstr1-hsn-summary.csv", "GSTR-1 Table 12: HSN/SAC summary, B2B and B2C, net of credit notes"),
    ("04-gstr1-credit-notes.csv", "Every credit note in the period, with its tax and where it is reported"),
    ("04a-gstr1-cdnr.csv", "GSTR-1 Table 9B: credit notes to registered buyers (CDNR)"),
    ("04b-gstr1-cdnur.csv", "GSTR-1 Table 9B: credit notes to unregistered buyers on B2CL invoices (CDNUR)"),
    ("05-gstr1-documents.csv", "GSTR-1 Table 13: documents issued, per series, with cancelled counts"),
    ("06-cancelled-bills.csv", "Cancelled bills with who cancelled them and why"),
    ("07-receipts-by-mode.csv", "Receipts by payment mode, reconciled to the sales total"),
    ("08-reverse-charge.csv", "Inward supplies under reverse charge (GSTR-3B 3.1(d))"),
    ("10-sales-register.csv", "Sales register: every paid bill"),
    ("11-purchase-register.csv", "Purchase register: stock purchases, with ITC status"),
    ("12-expense-register.csv", "Other expenses (stock purchases and salaries are in 11 and 13, not repeated here)"),
    ("13-salary-register.csv", "Salaries paid through payroll"),
    ("14-cash-book.csv", "Cash drawer: each shift's opening float, cash in and out, expected, counted, difference"),
    ("15-customers-owe-udhaar.csv", "Debtors (udhaar) as at the period end, oldest unpaid bill first"),
    ("15a-udhaar-ledger.csv", "Udhaar entries in the period: credit sales and collections"),
    ("16-supplier-dues.csv", "Creditors as at the period end, with ageing"),
    ("17-stock.csv", "Opening and closing stock, quantity and value"),
    ("18-expense-reconciliation.csv", "How the three expense registers add up to the expenses in Vidhura and the P&L"),
    ("20-profit-and-loss.csv", "Profit and loss by month, with credit notes and non-claimable GST"),
]


def zip_pack(start: date, end: date, label: str, business: str, location_ids=None) -> bytes:
    from sales.models import Order

    data = build(start, end, location_ids, label)
    who = data["identity"]
    s, e = _range(start, end)
    paid = _scoped(Order.objects.filter(status=Order.Status.PAID, paid_at__gte=s, paid_at__lt=e), location_ids)
    cns = defaultdict(list)
    for c in data["gstr1"]["credit_notes"]:
        cns[c["against_bill"]].append(c["credit_note"])
    sales = []
    for o in (paid.select_related("location", "discount_approved_by__user", "created_by__user")
              .prefetch_related("payments").order_by("paid_at", "bill_seq")):
        pays = list(o.payments.all())
        sales.append({
            "bill": o.bill_number, "date": timezone.localtime(o.paid_at).strftime("%Y-%m-%d %H:%M"),
            "outlet": o.location.name, "mode": MODE_NAMES.get(o.mode, o.mode), "customer": o.customer_name,
            "gstin": o.buyer_gstin, "place_of_supply": _state(o.place_of_supply),
            "gross_paise": o.gross_paise, "discount_paise": o.discount_paise, "discount_reason": o.discount_reason,
            "discount_by": (_member_name(o.discount_approved_by) or _member_name(o.created_by)) if o.discount_paise else "",
            "taxable_paise": o.taxable_paise, "cgst_paise": o.cgst_paise, "sgst_paise": o.sgst_paise,
            "igst_paise": o.igst_paise, "round_off_paise": o.round_off_paise, "total_paise": o.total_paise,
            "paid_by": " + ".join(f"{p.method} {_r(p.amount_paise)}" for p in pays),
            "refunded_paise": o.refunded_paise, "credit_notes": " ".join(cns.get(o.bill_number, []))})
    pl_rows = [{"month": f"{m.get('year')}-{int(m.get('month') or 0):02d}",
                "sales_incl_gst_less_refunds_paise": m.get("sales_paise"),
                "net_sales_before_gst_paise": m.get("net_sales_paise"),
                "less_credit_notes_paise": m.get("credit_notes_taxable_paise"),
                "cost_of_goods_paise": m.get("cost_of_goods_paise"), "gross_profit_paise": m.get("gross_profit_paise"),
                "operating_expenses_before_gst_paise": m.get("operating_expenses_paise"),
                "net_profit_in_app_paise": m.get("net_profit_paise"),
                "less_gst_not_claimable_paise": m.get("gst_not_claimable_paise"),
                "adjusted_net_profit_paise": m.get("adjusted_net_profit_paise")}
               for m in data["profit_and_loss"]]
    rcpt = data["receipts"]
    paid_bills = data["registers"]["sales"]["rows"]
    receipts = rcpt["rows"] + [{"mode": "Total", "payments": sum(r["payments"] for r in rcpt["rows"]),
                                "on_bills_paise": rcpt["on_bills_total_paise"],
                                "udhaar_collected_paise": sum(r["udhaar_collected_paise"] for r in rcpt["rows"]),
                                "refunds_paid_paise": sum(r["refunds_paid_paise"] for r in rcpt["rows"]),
                                "net_paise": sum(r["net_paise"] for r in rcpt["rows"])},
                               {"mode": f"Sales total ({paid_bills} paid bills)", "payments": None,
                                "on_bills_paise": rcpt["sales_total_paise"], "udhaar_collected_paise": None,
                                "refunds_paid_paise": None, "net_paise": None}]
    credit_notes = [{k: v for k, v in c.items() if k != "counted"} for c in data["gstr1"]["credit_notes"]]
    rows = data["_rows"]
    files = {
        "00-summary-gstr3b.csv": _summary(data),
        "01-gstr1-b2b-invoices.csv": _csv(data["gstr1"]["b2b"]),
        "02-gstr1-b2c-summary.csv": _csv(data["gstr1"]["b2cs"]),
        "03-gstr1-hsn-summary.csv": _csv(data["gstr1"]["hsn"]),
        "04-gstr1-credit-notes.csv": _csv(credit_notes),
        "04a-gstr1-cdnr.csv": _csv(data["gstr1"]["cdnr"]),
        "04b-gstr1-cdnur.csv": _csv(data["gstr1"]["cdnur"]),
        "05-gstr1-documents.csv": _csv(data["gstr1"]["documents_table"]),
        "06-cancelled-bills.csv": _csv(data["gstr1"]["cancelled_bills"]),
        "07-receipts-by-mode.csv": _csv(receipts),
        "08-reverse-charge.csv": _csv(rows["rcm"]),
        "10-sales-register.csv": _csv(sales),
        "11-purchase-register.csv": _csv(rows["purchases"]),
        "12-expense-register.csv": _csv(rows["expenses"]),
        "13-salary-register.csv": _csv(rows["salaries"]),
        "14-cash-book.csv": _csv(rows["cash_book"]),
        "15-customers-owe-udhaar.csv": _csv(data["receivables"]),
        "15a-udhaar-ledger.csv": _csv(rows["udhaar_ledger"]),
        "16-supplier-dues.csv": _csv(data["payables"] + [
            {"supplier": f"Advance paid: {a['supplier']}", "gstin": a["gstin"], "credit_days": "",
             "balance_paise": -a["advance_paise"], "not_due_paise": None, "overdue_1_30_paise": None,
             "overdue_31_60_paise": None, "overdue_over_60_paise": None, "oldest_due_on": "", "overdue_days": ""}
            for a in rows["advances"]]),
        "17-stock.csv": _csv(rows["stock"]),
        "18-expense-reconciliation.csv": _csv(data["reconciliation"]),
        "20-profit-and-loss.csv": _csv(pl_rows),
    }
    g3 = data["gstr3b"]
    lines = [f"{who['legal_name']}" + ("" if who["legal_name_recorded"] else " (trade name)"),
             f"GSTIN {who['gstin'] or 'not registered'} | PAN {who['pan'] or '-'} | {who['state']}",
             f"Address: {who['address']}",
             f"Financial year {who['financial_year']} | Period: {who['period']} ({start} to {end})",
             f"Dues and closing stock are as at {who['as_at']}. Prepared by Vidhura on {who['prepared_on']}.",
             "",
             f"Net GST payable in cash (estimate): Rs {_r(g3['net_payable_paise'])}"
             + (f" = output tax after ITC Rs {_r(g3['output_after_itc_paise'])} + reverse charge Rs "
                f"{_r(g3['rcm_cash_paise'])}" if g3["scheme"] == "regular" else ""),
             g3["note"], "",
             "Amounts are in rupees. Each CSV opens in Excel. Files:"]
    lines += [f"  {name}  {desc}" for name, desc in FILES]
    if data["checks"]:
        lines += ["", "Points to check:"] + [f"  [{c['level']}] {c['text']}" for c in data["checks"]]
    lines += ["", "Not covered by this pack: GSTR-2B matching, TDS/TCS, PF/ESI/professional tax, e-invoicing (IRN), "
                  "and the filing itself. Figures are prepared from bills, purchases and expenses recorded in Vidhura.",
              f"Business: {business}"]
    files["README.txt"] = "\n".join(lines) + "\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, "﻿" + text if name.endswith(".csv") else text)  # BOM: Excel opens it as UTF-8
    return buf.getvalue()


def public(data: dict) -> dict:
    """The summary for the screen (no full registers)."""
    return {k: v for k, v in json.loads(json.dumps(data, default=str)).items() if k != "_rows"}
