"""Upload any bill and Vidhura files it: a supplier invoice becomes a stock purchase (stock, costs and the menu's
costs follow when it's posted), anything else becomes an expense in the right group. The AI reads; the person
checks and confirms. Nothing is saved here.
"""

import base64

from django.conf import settings
from django.db.models import Q
from rest_framework.exceptions import ValidationError

from .models import MAIN_CATEGORIES, ExpenseCategory

FILE_TOOL = {
    "name": "file_bill",
    "description": "Say what kind of bill this is and copy what it says.",
    "input_schema": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["stock_purchase", "expense", "not_a_bill"],
                 "description": "stock_purchase: goods the shop keeps in stock or uses to make what it sells "
                                "(groceries, milk, vegetables, packaging, salon or shop products) matching the stock "
                                "list. expense: everything else the business pays for (electricity, water, gas, rent, "
                                "internet, repairs, printing, ads, fees, cleaning, salaries)."},
        "vendor": {"type": "string"}, "vendor_gstin": {"type": "string"}, "bill_number": {"type": "string"},
        "date": {"type": "string", "description": "YYYY-MM-DD"},
        "total_rupees": {"type": "number", "description": "The total paid, including GST"},
        "gst_rupees": {"type": "number"},
        "expense_group": {"type": "string", "enum": [k for k, _ in MAIN_CATEGORIES]},
        "summary": {"type": "string", "description": "What it was for, in a few words"},
        "lines": {"type": "array", "description": "For a stock purchase: each line", "items": {"type": "object",
                  "properties": {
                      "printed_name": {"type": "string"},
                      "stock_item": {"type": "string", "description": "The matching name from the stock list, or ''"},
                      "qty": {"type": "number", "description": "In the matched item's unit (500 g = 0.5 for kg)"},
                      "amount_rupees": {"type": "number", "description": "Line value before GST"},
                      "gst_rupees": {"type": "number"}},
                  "required": ["printed_name", "qty", "amount_rupees"]}},
    }, "required": ["kind"]},
}

IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")


def _paise(rupees) -> int:
    try:
        return int(round(float(rupees or 0) * 100))
    except (TypeError, ValueError):
        return 0


def read(file_bytes: bytes, media_type: str) -> dict:
    """Read one bill (photo or PDF) and return a draft for where it belongs."""
    from ai import llm
    from inventory.models import StockItem, Supplier
    from inventory.services import match_stock

    items = {s.name.lower(): s for s in StockItem.objects.filter(is_active=True)}
    stock_list = "\n".join(f"- {s.name} ({s.get_unit_display()})" for s in items.values()) or "(no stock items yet)"
    source = {"type": "base64", "media_type": media_type, "data": base64.b64encode(file_bytes).decode()}
    block = {"type": "document", "source": source} if media_type == "application/pdf" else {"type": "image", "source": source}
    message = llm.create(
        feature="ai.vision", model=settings.AI["FAST_MODEL"], max_tokens=1800, tools=[FILE_TOOL],
        system="You file bills for a small Indian business. Copy what is printed; never guess numbers that aren't "
               "there. Match stock lines to the shop's stock list only when it is clearly the same thing.",
        messages=[{"role": "user", "content": [
            block, {"type": "text", "text": f"The shop's stock list:\n{stock_list}\n\nFile this bill with file_bill."}]}],
    )
    data = next((dict(b.input or {}) for b in message.content if getattr(b, "type", "") == "tool_use"), None)
    if data is None:
        raise ValidationError({"detail": "Couldn't read that bill. Try a clearer photo."})
    kind = data.get("kind")
    common = {"vendor": (data.get("vendor") or "")[:120], "vendor_gstin": (data.get("vendor_gstin") or "")[:15],
              "bill_number": (data.get("bill_number") or "")[:40], "date": data.get("date") or None,
              "total_paise": _paise(data.get("total_rupees")), "gst_paise": _paise(data.get("gst_rupees")),
              "summary": (data.get("summary") or "")[:300]}
    if kind == "not_a_bill":
        return {"kind": "not_a_bill", "detail": "This doesn't look like a bill or receipt.", **common}
    if kind == "stock_purchase" and data.get("lines"):
        name = common["vendor"]
        supplier = (Supplier.objects.filter(Q(name__iexact=name) | Q(name__icontains=name[:12])).first()
                    if name else None)
        lines = []
        for ln in data.get("lines") or []:
            s = match_stock(ln.get("stock_item") or "", items)
            lines.append({"stock_item": str(s.id) if s else None, "stock_item_name": s.name if s else "",
                          "printed_name": (ln.get("printed_name") or "")[:120], "qty": ln.get("qty") or 0,
                          "amount_paise": _paise(ln.get("amount_rupees")), "gst_paise": _paise(ln.get("gst_rupees"))})
        return {"kind": "stock_purchase", **common, "purchase": {
            "supplier": str(supplier.id) if supplier else None, "supplier_name": name,
            "invoice_number": common["bill_number"], "invoice_date": common["date"], "lines": lines},
            "unmatched": sum(1 for ln in lines if not ln["stock_item"])}
    group = data.get("expense_group") if data.get("expense_group") in dict(MAIN_CATEGORIES) else "admin"
    category = ExpenseCategory.objects.filter(main=group, is_active=True).first()
    return {"kind": "expense", **common, "expense": {
        "vendor": common["vendor"], "vendor_gstin": common["vendor_gstin"], "bill_number": common["bill_number"],
        "spent_on": common["date"], "amount_paise": common["total_paise"], "gst_paise": common["gst_paise"],
        "main_category": group, "category": str(category.id) if category else None, "note": common["summary"]}}
