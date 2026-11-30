"""GST arithmetic. Pure functions on integer paise, rounded half-up, so every screen and report agrees.

Rules:
- Exclusive price: taxable = gross − discount; tax = taxable × rate; total = taxable + tax.
- Inclusive price: total = gross − discount; tax = total × rate ÷ (1 + rate); taxable = total − tax.
- A business on the composition scheme, or not registered, charges no GST on the bill: inclusive lines keep
  their total, exclusive lines drop to their taxable value.
- Intra-state: CGST = half of the tax (rounded half-up), SGST = the rest. Inter-state: IGST = all of it.
- A bill discount is spread over lines in proportion to their gross; the last line takes the rounding remainder.
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal


def rnd(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass
class Line:
    unit_price_paise: int
    qty: Decimal
    tax_bp: int
    inclusive: bool
    gross_paise: int = 0
    discount_paise: int = 0
    taxable_paise: int = 0
    tax_paise: int = 0
    total_paise: int = 0


@dataclass
class Totals:
    gross_paise: int = 0
    discount_paise: int = 0
    taxable_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    igst_paise: int = 0
    round_off_paise: int = 0
    total_paise: int = 0
    by_rate: dict = field(default_factory=dict)  # tax_bp -> {taxable, cgst, sgst, igst}


def spread_discount(lines: list[Line], discount_paise: int) -> None:
    gross_total = sum(line.gross_paise for line in lines)
    if discount_paise <= 0 or gross_total <= 0:
        return
    discount_paise = min(discount_paise, gross_total)
    remaining = discount_paise
    for i, line in enumerate(lines):
        if i == len(lines) - 1:
            share = remaining
        else:
            share = rnd(Decimal(discount_paise) * line.gross_paise / gross_total)
            share = min(share, remaining)
        line.discount_paise = share
        remaining -= share


def compute(lines: list[Line], *, discount_paise: int = 0, charges_gst: bool = True, interstate: bool = False,
            round_to_rupee: bool = True) -> Totals:
    for line in lines:
        line.gross_paise = rnd(Decimal(line.unit_price_paise) * Decimal(line.qty))
        line.discount_paise = 0
    spread_discount(lines, discount_paise)

    totals = Totals()
    for line in lines:
        net = line.gross_paise - line.discount_paise
        rate = Decimal(line.tax_bp)
        if not charges_gst or line.tax_bp == 0:
            line.tax_paise = 0
            line.taxable_paise = net
            line.total_paise = net
        elif line.inclusive:
            line.total_paise = net
            line.tax_paise = rnd(Decimal(net) * rate / (Decimal(10000) + rate))
            line.taxable_paise = net - line.tax_paise
        else:
            line.taxable_paise = net
            line.tax_paise = rnd(Decimal(net) * rate / Decimal(10000))
            line.total_paise = net + line.tax_paise
        totals.gross_paise += line.gross_paise
        totals.discount_paise += line.discount_paise
        totals.taxable_paise += line.taxable_paise
        bucket = totals.by_rate.setdefault(line.tax_bp if charges_gst else 0,
                                           {"taxable_paise": 0, "tax_paise": 0, "cgst_paise": 0, "sgst_paise": 0,
                                            "igst_paise": 0})
        bucket["taxable_paise"] += line.taxable_paise
        bucket["tax_paise"] += line.tax_paise

    for bucket in totals.by_rate.values():
        tax = bucket["tax_paise"]
        if interstate:
            bucket["igst_paise"] = tax
        else:
            bucket["cgst_paise"] = rnd(Decimal(tax) / 2)
            bucket["sgst_paise"] = tax - bucket["cgst_paise"]
        totals.cgst_paise += bucket["cgst_paise"]
        totals.sgst_paise += bucket["sgst_paise"]
        totals.igst_paise += bucket["igst_paise"]

    exact = sum(line.total_paise for line in lines)
    if round_to_rupee:
        rounded = rnd(Decimal(exact) / 100) * 100
        totals.round_off_paise = rounded - exact
        totals.total_paise = rounded
    else:
        totals.total_paise = exact
    return totals


def amount_in_words(paise: int) -> str:
    """Indian numbering: 'Rupees One Lakh Twenty Thousand Five Hundred and Fifty Paise Only'."""
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
            "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def two(n):
        return ones[n] if n < 20 else (tens[n // 10] + (" " + ones[n % 10] if n % 10 else ""))

    def three(n):
        hundred, rest = divmod(n, 100)
        parts = [f"{ones[hundred]} Hundred"] if hundred else []
        if rest:
            parts.append(two(rest))
        return " ".join(parts)

    rupees, p = divmod(abs(int(paise)), 100)
    if rupees == 0 and p == 0:
        return "Rupees Zero Only"
    parts = []
    crore, rupees = divmod(rupees, 10_000_000)
    lakh, rupees = divmod(rupees, 100_000)
    thousand, rupees = divmod(rupees, 1000)
    if crore:
        parts.append(f"{three(crore) if crore < 1000 else str(crore)} Crore")
    if lakh:
        parts.append(f"{two(lakh)} Lakh")
    if thousand:
        parts.append(f"{two(thousand)} Thousand")
    if rupees:
        parts.append(three(rupees))
    words = "Rupees " + " ".join(parts) if parts else "Rupees Zero"
    if p:
        words += f" and {two(p)} Paise"
    return words + " Only"
