"""A bill as a one-page PDF, to attach to an email or send on WhatsApp. Written by hand (plain PDF 1.4, the built-in
Helvetica font), so no extra package is needed. Helvetica has no rupee sign or Indian scripts: amounts read "Rs" and
names in other scripts are written as close as Latin-1 allows; the digital bill link carries the full version."""

from __future__ import annotations

import unicodedata

PAGE_W, PAGE_H = 595, 842  # A4 in points
LEFT, RIGHT = 50, 545


def _latin(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "").replace("₹", "Rs "))
    return "".join(ch if ord(ch) < 256 else "-" for ch in text if not unicodedata.combining(ch))


def _esc(text: str) -> str:
    return _latin(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _width(text: str, size: float) -> float:
    return len(_latin(text)) * size * 0.5  # Helvetica averages about half the font size per character


def _rs(paise: int) -> str:
    return f"Rs {paise / 100:,.2f}"


def document(rows: list[tuple]) -> bytes:
    """rows: (text, size, bold) top to bottom, or (left, right, size, bold) for a line with an amount on the right."""
    ops, y = [], PAGE_H - 60
    for row in rows:
        if y < 50:
            break  # one page; the bill link has everything
        if len(row) == 4:
            left, right, size, bold = row
            font = "F2" if bold else "F1"
            ops.append(f"BT /{font} {size} Tf {LEFT} {y} Td ({_esc(left)}) Tj ET")
            ops.append(f"BT /{font} {size} Tf {RIGHT - _width(right, size):.1f} {y} Td ({_esc(right)}) Tj ET")
        else:
            text, size, bold = row
            if text == "---":
                ops.append(f"0.8 G {LEFT} {y + 4} m {RIGHT} {y + 4} l S 0 G")
                size = 4
            else:
                ops.append(f"BT /{'F2' if bold else 'F1'} {size} Tf {LEFT} {y} Td ({_esc(text)}) Tj ET")
        y -= size + 7
    stream = "\n".join(ops).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
         "/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>").encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def bill_pdf(order) -> bytes:
    """The bill's own receipt (sales.receipts, the same one the screen and the printer use), as a PDF."""
    from sales.receipts import build_receipt

    r = build_receipt(order, show_phone=False)
    loc, totals = r.get("location") or {}, r.get("totals") or {}
    rows: list[tuple] = [(r["business"]["name"], 18, True)]
    if r["business"].get("legal_name") and r["business"]["legal_name"] != r["business"]["name"]:
        rows.append((r["business"]["legal_name"], 10, False))
    place = ", ".join(x for x in [loc.get("name"), loc.get("address"), loc.get("city"), loc.get("pincode")] if x)
    if place:
        rows.append((place, 10, False))
    if loc.get("gstin"):
        rows.append((f"GSTIN {loc['gstin']}", 10, False))
    rows += [("", 6, False), (r.get("title") or "Bill", 14, True),
             (f"Bill {r['bill_number']}", f"{(r.get('date') or '')[:10]}", 11, False)]
    if (r.get("customer") or {}).get("name"):
        rows.append((f"Customer: {r['customer']['name']}", 11, False))
    rows.append(("---", 0, False))
    for li in r.get("lines", [])[:40]:
        rows.append((f"{li['name']}  x {li['qty']}", _rs(li.get("total_paise") or 0), 11, False))
    rows.append(("---", 0, False))
    if totals.get("discount_paise"):
        rows.append(("Discount", "- " + _rs(totals["discount_paise"]), 10, False))
    for key, label in (("cgst_paise", "CGST"), ("sgst_paise", "SGST"), ("igst_paise", "IGST")):
        if totals.get(key):
            rows.append((label, _rs(totals[key]), 10, False))
    if totals.get("round_off_paise"):
        rows.append(("Round off", _rs(totals["round_off_paise"]), 10, False))
    rows.append(("Total", _rs(totals.get("total_paise") or order.total_paise), 13, True))
    if r.get("amount_in_words"):
        rows.append((r["amount_in_words"], 9, False))
    paid = ", ".join(f"{p['method'].upper()} {_rs(p['amount_paise'])}" for p in r.get("payments", []))
    if paid:
        rows.append((f"Paid: {paid}", 10, False))
    if totals.get("refunded_paise"):
        rows.append(("Refunded", _rs(totals["refunded_paise"]), 10, False))
    rows += [("", 6, False), (r.get("footer") or "Thank you!", 10, False)]
    return document(rows)
