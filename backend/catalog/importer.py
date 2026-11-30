"""Bring a whole menu or product list in at once: CSV, pasted rows, or a photo / text the AI reads.

Nothing is saved until the person has seen the preview. Rows with the same name and different sizes become one item
with sizes. An item that already exists (same name) is updated instead of duplicated.
"""

import base64
import csv
import io
import re
from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework.exceptions import ValidationError

from audit.services import record

from .models import GST_RATES_BP, Category, Item, ItemVariant

MAX_ROWS = 1000
COLUMNS = {
    "name": ("name", "item", "item name", "product", "product name", "service", "dish", "particulars"),
    "category": ("category", "section", "group", "department", "menu section"),
    "price": ("price", "rate", "mrp", "selling price", "sale price", "amount", "price (rs)", "price rs"),
    "cost": ("cost", "cost price", "purchase price", "buying price"),
    "gst": ("gst", "gst %", "gst%", "tax", "tax %", "tax%", "gst rate"),
    "hsn": ("hsn", "sac", "hsn/sac", "hsn code"),
    "kind": ("type", "kind", "product/service"),
    "code": ("code", "short code", "item code", "sku"),
    "barcode": ("barcode", "ean", "upc"),
    "size": ("size", "variant", "portion", "pack"),
    "duration": ("duration", "minutes", "mins", "time (min)"),
    "description": ("description", "details", "about"),
}
_ALIASES = {alias: field for field, aliases in COLUMNS.items() for alias in aliases}


def _money(value) -> int | None:
    text = re.sub(r"[^\d.]", "", str(value or ""))
    if not text:
        return None
    try:
        return int((Decimal(text) * 100).quantize(Decimal(1)))
    except InvalidOperation:
        return None


def parse_csv(text: str) -> list[dict]:
    """CSV (or tab-separated, as pasted from a spreadsheet) with a header row, column names matched loosely."""
    text = (text or "").strip()
    if not text:
        raise ValidationError({"csv": "Paste or upload the list first."})
    dialect = "excel-tab" if "\t" in text.splitlines()[0] else "excel"
    reader = csv.reader(io.StringIO(text), dialect=dialect)
    header = [h.strip().lower() for h in next(reader)]
    fields = [_ALIASES.get(h) for h in header]
    if "name" not in fields or "price" not in fields:
        raise ValidationError({"csv": "The first row needs column names, with at least a name and a price column."})
    rows = []
    for cells in reader:
        if not any(c.strip() for c in cells):
            continue
        rows.append({f: cells[i].strip() for i, f in enumerate(fields) if f and i < len(cells)})
        if len(rows) > MAX_ROWS:
            raise ValidationError({"csv": f"Up to {MAX_ROWS} rows at a time."})
    return rows


def _gst_bp(value, kind: str) -> tuple[int | None, str]:
    if value in (None, ""):
        return (1800 if kind == "service" else 500), ""
    bp = _money(value)  # "5" or "5%" -> 500
    if bp not in GST_RATES_BP:
        return None, f"GST {value} isn't a GST rate (0, 0.25, 3, 5, 12, 18, 28 or 40%)."
    return bp, ""


def normalise(rows: list[dict], default_kind: str = "product") -> list[dict]:
    """Check every row and say what would happen to it."""
    existing = {i.name.lower(): i for i in Item.objects.all()}
    out = []
    for n, raw in enumerate(rows, 1):
        kind = str(raw.get("kind") or default_kind).strip().lower()
        kind = "service" if kind.startswith("serv") else "product"
        price = raw.get("price_paise") if raw.get("price_paise") is not None else _money(raw.get("price"))
        cost = raw.get("cost_paise") if raw.get("cost_paise") is not None else _money(raw.get("cost"))
        tax, tax_error = _gst_bp(raw.get("gst"), kind)
        name = str(raw.get("name") or "").strip()[:120]
        errors = [e for e in [
            "" if name else "No name.",
            "" if price and price > 0 else "No price.",
            tax_error,
            "" if not str(raw.get("hsn") or "").strip() or len(re.sub(r"\D", "", str(raw["hsn"]))) in (4, 6, 8)
            else "HSN/SAC has 4, 6 or 8 digits.",
        ] if e]
        duration = re.sub(r"\D", "", str(raw.get("duration") or ""))
        out.append({
            "row": n, "name": name, "category": str(raw.get("category") or "Other").strip()[:80] or "Other",
            "size": str(raw.get("size") or "").strip()[:60], "price_paise": price, "cost_paise": cost,
            "tax_bp": tax, "hsn_code": re.sub(r"\D", "", str(raw.get("hsn") or ""))[:8], "kind": kind,
            "code": str(raw.get("code") or "").strip()[:12], "barcode": re.sub(r"\s", "", str(raw.get("barcode") or ""))[:32],
            "duration_min": int(duration) if duration else None,
            "description": str(raw.get("description") or "").strip()[:300],
            "action": "update" if name.lower() in existing else "create", "errors": errors,
        })
    return out


@transaction.atomic
def import_rows(rows: list[dict], membership) -> dict:
    """Save checked rows. Rows with errors are skipped; the rest go in together."""
    good = [r for r in rows if not r["errors"]]
    categories = {c.name.lower(): c for c in Category.objects.all()}
    items = {i.name.lower(): i for i in Item.objects.all()}
    made_categories, created, updated = 0, 0, 0
    by_name: dict[str, list[dict]] = {}
    for r in good:
        by_name.setdefault(r["name"].lower(), []).append(r)
    for key, group in by_name.items():
        first = group[0]
        cat = categories.get(first["category"].lower())
        if cat is None:
            cat = Category.objects.create(name=first["category"], position=len(categories))
            categories[cat.name.lower()] = cat
            made_categories += 1
        sized = [r for r in group if r["size"]]
        price = min(r["price_paise"] for r in group)
        fields = {"category": cat, "kind": first["kind"], "price_paise": price, "tax_bp": first["tax_bp"],
                  "hsn_code": first["hsn_code"], "description": first["description"], "duration_min": first["duration_min"]}
        if first["cost_paise"] is not None and not sized:
            fields["cost_paise"] = first["cost_paise"]
        if first["code"]:
            fields["code"] = first["code"]
        if first["barcode"]:
            fields["barcode"] = first["barcode"]
        item = items.get(key)
        if item is None:
            item = Item.objects.create(name=first["name"], is_active=True, **fields)
            items[key] = item
            created += 1
        else:
            for k, v in fields.items():
                setattr(item, k, v)
            item.is_active = True
            item.save()
            updated += 1
        for pos, r in enumerate(sized):
            ItemVariant.objects.update_or_create(item=item, name=r["size"], defaults={
                "price_paise": r["price_paise"], "cost_paise": r["cost_paise"], "position": pos, "is_active": True})
    record("catalog.imported", summary=f"Menu import: {created} new, {updated} updated, {made_categories} new categories")
    return {"created": created, "updated": updated, "categories_created": made_categories,
            "skipped": len(rows) - len(good)}


MENU_TOOL = {
    "name": "menu_rows",
    "description": "Record every item on this menu or price list.",
    "input_schema": {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "category": {"type": "string", "description": "The section it is listed under"},
        "price_rupees": {"type": "number"}, "size": {"type": "string", "description": "e.g. Regular, Large, Half"},
        "description": {"type": "string"},
        "kind": {"type": "string", "enum": ["product", "service"]}}, "required": ["name", "price_rupees"]}}},
        "required": ["items"]},
}


def read_menu(*, text: str = "", image: bytes | None = None, media_type: str = "") -> list[dict]:
    """The AI reads a menu photo or pasted text into rows for the preview. Nothing is saved."""
    from django.conf import settings

    from ai import llm

    content: list[dict] = []
    if image:
        content.append({"type": "image", "source": {"type": "base64", "media_type": media_type,
                                                    "data": base64.b64encode(image).decode()}})
    if text:
        content.append({"type": "text", "text": text[:20000]})
    content.append({"type": "text", "text": "Read this menu / price list and call menu_rows with every item. "
                                            "When one dish has several sizes or portions, give one row per size."})
    message = llm.create(
        feature="ai.vision" if image else "ai.chat", model=settings.AI["FAST_MODEL"], max_tokens=4000,
        tools=[MENU_TOOL],
        system="You read Indian restaurant menus, salon price lists and shop price lists. Copy names and prices "
               "exactly as printed; never invent items or prices.",
        messages=[{"role": "user", "content": content}],
    )
    for block in message.content:
        if getattr(block, "type", "") == "tool_use":
            return [{"name": r.get("name", ""), "category": r.get("category", ""), "price": r.get("price_rupees"),
                     "size": r.get("size", ""), "description": r.get("description", ""), "kind": r.get("kind", "")}
                    for r in (block.input or {}).get("items", [])][:MAX_ROWS]
    raise ValidationError({"detail": "Couldn't read that menu. Try a clearer photo, or paste the text."})
