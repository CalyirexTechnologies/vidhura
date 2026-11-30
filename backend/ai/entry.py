"""Give it to Vidhura: type, say, photograph or upload anything (a bill, a menu, a staff list, a supplier's card,
"we bought 10 kg sugar for 450"), and Vidhura prepares drafts for the right screens. Nothing is saved until a person
checks, edits and approves each draft. Approving saves it through the same API the screens use, so every rule,
permission and audit entry applies exactly as if the person had typed it in.
"""

import base64
import csv
import io
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record

from . import sheets

log = logging.getLogger("ai.entry")


@dataclass(frozen=True)
class F:
    key: str
    label: str
    type: str = "text"  # text | money | number | date | datetime | select | bool | phone | ref:<kind> | lines
    required: bool = False
    choices: tuple = ()
    sub: tuple = ()
    hint: str = ""


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    perm: str
    path: str
    href: str
    fields: tuple
    about: str
    extra: dict = field(default_factory=dict)


MAINS = ("rent", "salaries", "utilities", "supplies", "packaging", "repairs", "marketing", "admin")
LINE = (F("stock_item", "Stock item", "ref:stock_item", True), F("qty", "Quantity", "number", True),
        F("amount_paise", "Amount before GST", "money", True), F("gst_paise", "GST", "money"))

KINDS = {k.key: k for k in [
    Kind("expense", "Expense", "money.expenses.manage", "/api/money/expenses/", "/app/money?tab=expenses", (
        F("vendor", "Paid to"), F("amount_paise", "Amount (with GST)", "money", True), F("gst_paise", "GST in it", "money"),
        F("spent_on", "Date", "date", True), F("category", "Category", "ref:expense_category", True),
        F("bill_number", "Bill number"), F("paid_by", "Paid by", "select", choices=("cash", "upi", "card", "bank", "owner")),
        F("note", "What it was for"), F("location", "Outlet", "ref:location", True)),
        "Rent, electricity, repairs, internet, printing, cleaning: money paid that isn't stock."),
    Kind("stock_purchase", "Stock purchase", "inventory.stock.manage", "/api/inventory/purchases/",
         "/app/inventory?tab=purchases", (
             F("supplier", "Supplier", "ref:supplier"), F("invoice_number", "Invoice number"),
             F("invoice_date", "Invoice date", "date", True), F("location", "Outlet", "ref:location", True),
             F("lines", "Items", "lines", True, sub=LINE), F("post_now", "Add to stock now", "bool"),
             F("note", "Note")),
         "Goods bought for stock or to make what you sell (milk, vegetables, coffee, packaging)."),
    Kind("supplier", "Supplier", "inventory.stock.manage", "/api/inventory/suppliers/", "/app/inventory?tab=suppliers", (
        F("name", "Name", required=True), F("phone", "Phone", "phone"), F("gstin", "GSTIN"),
        F("credit_days", "Credit days", "number"), F("lead_days", "Delivery takes (days)", "number"),
        F("upi_id", "UPI ID"), F("note", "Note")),
        "A shop or company you buy from."),
    Kind("stock_item", "Stock item", "inventory.stock.manage", "/api/inventory/items/", "/app/inventory?tab=stock", (
        F("name", "Name", required=True), F("unit", "Unit", "select", True, choices=("kg", "g", "l", "ml", "pc")),
        F("group", "Group"), F("cost_per_unit_paise", "Cost per unit", "money"), F("par_level", "Keep at least", "number"),
        F("supplier", "Usual supplier", "ref:supplier")),
        "Something you keep in stock (an ingredient, a consumable)."),
    Kind("menu_item", "Menu item", "catalog.items.manage", "/api/catalog/items/", "/app/catalog", (
        F("name", "Name", required=True), F("price_paise", "Price", "money", True),
        F("category", "Category", "ref:menu_category"), F("description", "Description"),
        F("tax_bp", "GST", "select", choices=("0", "500", "1200", "1800")),
        F("kind", "Type", "select", choices=("product", "service")), F("duration_min", "Takes (minutes)", "number")),
        "Something you sell: a dish, a drink, a product or a service."),
    Kind("customer", "Customer", "customers.records.manage", "/api/customers/", "/app/customers", (
        F("phone", "Phone", "phone", True), F("name", "Name"), F("birthday", "Birthday (DD-MM)"),
        F("marketing_opt_in", "Said yes to offers", "bool"), F("credit_limit_paise", "Udhaar limit", "money"),
        F("notes", "Notes")),
        "A customer, with their phone number."),
    Kind("team_member", "Team member", "people.members.manage", "/api/members/", "/app/settings/team", (
        F("name", "Name", required=True), F("phone", "Phone", "phone", True), F("role_id", "Role", "ref:role", True),
        F("title", "Job title"), F("location", "Outlet", "ref:location")),
        "Someone who works here. They get an invite to sign in."),
    Kind("recurring_bill", "Regular bill", "money.expenses.manage", "/api/money/recurring/", "/app/money?tab=recurring", (
        F("name", "Name", required=True), F("amount_paise", "Amount", "money", True),
        F("frequency", "Every", "select", True, choices=("weekly", "monthly", "quarterly", "yearly")),
        F("starts_on", "First due on", "date", True), F("category", "Category", "ref:expense_category", True),
        F("vendor", "Paid to"), F("location", "Outlet", "ref:location", True)),
        "A bill that comes again and again: rent, salary of a contractor, internet, AMC."),
    Kind("offer", "Offer code", "marketing.coupons.manage", "/api/marketing/offers/", "/app/marketing?tab=offers", (
        F("code", "Code", required=True), F("name", "Name", required=True),
        F("kind", "Type", "select", True, choices=("percent", "flat")),
        F("value", "Value (% or ₹)", "number", True), F("min_bill_paise", "Minimum bill", "money"),
        F("valid_until", "Valid till", "date")),
        "A discount code customers show at the counter."),
    Kind("task", "Task", "tasks.items.manage", "/api/tasks/", "/app/todo", (
        F("title", "What to do", required=True), F("due_at", "By", "datetime"),
        F("assignee_member", "Who", "ref:member"), F("location", "Outlet", "ref:location", True)),
        "Something someone needs to do."),
    Kind("table", "Table", "resources.setup.manage", "/api/resources/", "/app/floor-board", (
        F("name", "Name", required=True), F("capacity", "Seats", "number", True), F("floor", "Floor", "ref:floor"),
        F("kind", "Type", "select", choices=("table", "chair", "station", "room", "bed", "bay", "other")),
        F("location", "Outlet", "ref:location", True)),
        "A table (or a chair, station or room) and how many it seats."),
    Kind("wastage", "Wastage", "inventory.wastage.record", "/api/inventory/wastage/", "/app/inventory?tab=wastage", (
        F("stock_item", "Stock item", "ref:stock_item", True), F("qty", "Quantity", "number", True),
        F("reason", "Why", "select", True, choices=("expired", "spoiled", "spilled", "burnt", "sample", "staff", "other")),
        F("note", "Note"), F("location", "Outlet", "ref:location", True)),
        "Stock thrown away or used up without a sale."),
]}


# ---- what the person can pick from ---------------------------------------------------------------------------------

def options(perms: frozenset, location_ids=None) -> dict:
    """Choices for every reference field, so a draft's form can show pick-lists."""
    from access.models import Role
    from catalog.models import Category
    from inventory.models import StockItem, Supplier
    from money.models import ExpenseCategory
    from resources.models import Floor
    from tenancy.models import Location, Membership

    locs = Location.objects.filter(is_active=True).order_by("created_at")
    if location_ids is not None:
        locs = locs.filter(id__in=location_ids)
    return {
        "location": [{"id": str(x.id), "label": x.name} for x in locs],
        "expense_category": [{"id": str(c.id), "label": c.name, "group": c.main}
                             for c in ExpenseCategory.objects.filter(is_active=True).order_by("main", "name")],
        "stock_item": [{"id": str(s.id), "label": s.name, "unit": s.unit}
                       for s in StockItem.objects.filter(is_active=True).order_by("name")],
        "supplier": [{"id": str(s.id), "label": s.name} for s in Supplier.objects.filter(is_active=True).order_by("name")],
        "menu_category": [{"id": str(c.id), "label": c.name} for c in Category.objects.filter(is_active=True)
                          .order_by("position", "name")],
        "role": [{"id": str(r.id), "label": r.name} for r in Role.objects.filter(assignable=True).exclude(key="owner")
                 .order_by("rank", "name")],
        "floor": [{"id": str(f.id), "label": f.name} for f in Floor.objects.filter(is_active=True)],
        "member": [{"id": str(m.id), "label": (m.user.name if m.user_id else "") or m.title}
                   for m in Membership.objects.filter(status="active").select_related("user")],
    }


def kinds_for(perms: frozenset) -> list[dict]:
    def spec(f: F) -> dict:
        d = {"key": f.key, "label": f.label, "type": f.type, "required": f.required, "choices": list(f.choices)}
        if f.sub:
            d["sub"] = [spec(s) for s in f.sub]
        return d
    return [{"key": k.key, "label": k.label, "about": k.about, "allowed": k.perm in perms,
             "fields": [spec(f) for f in k.fields]} for k in KINDS.values()]


# ---- reading what the person gave ----------------------------------------------------------------------------------

TOOL = {
    "name": "prepare_records",
    "description": "Turn what the person gave into records to add. One record per thing to add.",
    "input_schema": {"type": "object", "properties": {"records": {"type": "array", "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "values": {"type": "object", "description": "Field values by field key. Money in rupees (numbers). Dates "
                                                    "YYYY-MM-DD. For a reference field give the NAME from the lists."},
        "note": {"type": "string", "description": "Anything the person should check, in a few words"},
    }, "required": ["kind", "values"]}}}, "required": ["records"]},
}

IMAGE = ("image/jpeg", "image/png", "image/webp")
MAX_FILES, MAX_BYTES = 5, 8_000_000


def _prompt(opts: dict) -> str:
    def names(key, n=80):
        return ", ".join(o["label"] for o in opts[key][:n]) or "(none yet)"
    kinds = "\n".join(f"- {k.key}: {k.about} Fields: " + ", ".join(
        f"{_mkey(f)}{'*' if f.required else ''} ({f.type}{': ' + '/'.join(f.choices) if f.choices else ''})"
        + (" [each line: " + ", ".join(_mkey(s) for s in f.sub) + "]" if f.sub else "") for f in k.fields)
        for k in KINDS.values())
    today = timezone.localdate()
    return (
        "You help a small Indian business enter its records. Read what the person gave and call prepare_records "
        "with one record per thing to add, in the right kind. Copy what is there; never invent numbers, phones or "
        "names. Leave a field out when you don't know it. A bill for goods kept in stock is a stock_purchase; other "
        "bills are expenses. A menu or price list becomes menu_item records. A list of people with phones becomes "
        "customers (or team members if they work here). Money is in rupees. Starred fields are needed.\n\n"
        f"Today is {today:%A %d %B %Y} ({today.isoformat()}).\n\nKinds:\n{kinds}\n\n"
        f"Outlets: {names('location')}\nExpense categories (group): "
        + ", ".join(f"{o['label']} ({o['group']})" for o in opts["expense_category"])
        + f"\nStock items: {names('stock_item', 150)}\nSuppliers: {names('supplier')}\n"
        f"Menu categories: {names('menu_category')}\nRoles: {names('role')}\nFloors: {names('floor')}\n"
        f"Team: {names('member')}"
    )


def _file_blocks(files) -> list[dict]:
    blocks = []
    for f in files[:MAX_FILES]:
        data = f.read()
        if len(data) > MAX_BYTES:
            raise ValidationError({"files": f"{f.name} is over 8 MB."})
        ctype = (f.content_type or "").lower()
        name = getattr(f, "name", "file")
        if ctype in IMAGE:
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": ctype,
                                                        "data": base64.b64encode(data).decode()}})
        elif ctype == "application/pdf" or name.lower().endswith(".pdf"):
            blocks.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                           "data": base64.b64encode(data).decode()}})
        elif sheets.is_xlsx(name, ctype):
            try:
                blocks.append({"type": "text", "text": sheets.as_text(name, data)})
            except sheets.SheetError as exc:
                raise ValidationError({"files": f"{name}: {exc}"}) from exc
        elif name.lower().endswith(".xls"):
            raise ValidationError({"files": f"{name} is an old Excel file. Save it as .xlsx or CSV and attach it again."})
        elif ctype in ("text/csv", "text/plain", "application/vnd.ms-excel") or name.lower().endswith((".csv", ".txt")):
            text = data.decode("utf-8", errors="replace")
            if name.lower().endswith(".csv") or ctype == "text/csv":
                rows = list(csv.reader(io.StringIO(text)))[:300]
                text = "\n".join(" | ".join(r) for r in rows)
            blocks.append({"type": "text", "text": f"File {name}:\n{text[:30000]}"})
        else:
            raise ValidationError({"files": f"{name}: use a photo, PDF, Excel (.xlsx), CSV or text file."})
        blocks.append({"type": "text", "text": f"(That was {name}.)"})
    return blocks


def read(*, text: str = "", files=(), membership, perms, location_ids=None, source: str = "text"):
    """Ask the AI to turn the input into drafts. Returns the saved drafts (nothing is added to the business yet)."""
    import uuid

    from django.conf import settings

    from . import llm
    from .models import EntryDraft

    if not text.strip() and not files:
        raise ValidationError({"text": "Type, say or upload what to add."})
    opts = options(perms, location_ids)
    content = _file_blocks(list(files))
    content.append({"type": "text", "text": (text.strip() or "Add what is in these files.")[:6000]})
    # A spreadsheet can hold many rows: give the model room for up to 80 drafts.
    message = llm.create(feature="ai.vision" if files else "ai.chat", model=settings.AI["MODEL"], max_tokens=8000 if files else 4000,
                         tools=[TOOL], system=_prompt(opts), messages=[{"role": "user", "content": content}])
    records = []
    for b in message.content:
        if getattr(b, "type", "") == "tool_use":
            records.extend((b.input or {}).get("records") or [])
    if not records:
        raise ValidationError({"detail": "Vidhura couldn't find anything to add in that. Try saying what it is."})
    batch = uuid.uuid4()
    first_file = list(files)[0] if files else None
    out = []
    for r in records[:80]:
        kind = KINDS.get(r.get("kind"))
        if kind is None:
            continue
        data, notes = _resolve(kind, r.get("values") or {}, opts)
        note = "; ".join(x for x in [r.get("note") or "", *notes] if x)[:300]
        d = EntryDraft.objects.create(batch=batch, kind=kind.key, data=data, note=note, source=source,
                                      source_name=getattr(first_file, "name", "")[:120], title=_title(kind, data, opts),
                                      created_by=membership)
        if first_file is not None and kind.key in ("expense", "stock_purchase"):
            first_file.seek(0)
            d.file.save(f"{d.id}-{first_file.name}"[-80:], first_file, save=True)
        out.append(d)
    record("ai.entries_prepared", summary=f"Vidhura prepared {len(out)} draft{'s' if len(out) != 1 else ''} to check")
    return out


# ---- names -> ids, rupees -> paise ---------------------------------------------------------------------------------

def _best(name: str, choices: list[dict]):
    if name is None or name == "":
        return None
    n = str(name).strip().lower()
    if re.fullmatch(r"[0-9a-f-]{36}", n):
        return next((c for c in choices if c["id"] == n), None)
    exact = next((c for c in choices if c["label"].lower() == n), None)
    if exact:
        return exact
    n2 = re.sub(r"\s*\([^)]*\)\s*$", "", n)
    part = [c for c in choices if n2 and (n2 in c["label"].lower() or c["label"].lower() in n2)]
    return max(part, key=lambda c: len(c["label"])) if part else None


def _money(v) -> int | None:
    if v in (None, ""):
        return None
    try:
        return int(round(float(str(v).replace(",", "").replace("₹", "").strip()) * 100))
    except ValueError:
        return None


def _value(f: F, raw, opts: dict, notes: list):
    if raw in (None, ""):
        return None
    if f.type == "money":
        return _money(raw)
    if f.type == "number":
        try:
            n = float(str(raw).replace(",", ""))
            return int(n) if n.is_integer() else n
        except ValueError:
            return None
    if f.type == "bool":
        return raw if isinstance(raw, bool) else str(raw).lower() in ("true", "yes", "1")
    if f.type == "select":
        v = str(raw).strip().lower()
        if f.key == "tax_bp" and v.rstrip("%").replace(".", "").isdigit():
            v = str(int(float(v.rstrip("%")) * (100 if float(v.rstrip("%")) <= 28 else 1)))
        return v if v in f.choices else None
    if f.type.startswith("ref:"):
        hit = _best(raw, opts[f.type[4:]])
        if hit is None:
            notes.append(f"No {f.label.lower()} called '{raw}': pick one")
            return None
        return hit["id"]
    return str(raw).strip()[:300]


def _mkey(f) -> str:
    """The key the AI sees: money in rupees, so 'amount_paise' is offered as 'amount_rupees' (a model told
    'paise' in the name sends paise, and ₹500 became ₹50,000)."""
    return f.key[:-6] + "_rupees" if f.type == "money" and f.key.endswith("_paise") else f.key


def _given(values: dict, f):
    """What the AI gave for a field: the rupee key first; an old-style *_paise key is still read as rupees."""
    v, old = values.get(_mkey(f)), values.get(f.key)
    return old if v in (None, "") or (not v and old) else v


def _resolve(kind: Kind, values: dict, opts: dict) -> tuple[dict, list[str]]:
    notes: list[str] = []
    data = {}
    for f in kind.fields:
        if f.type == "lines":
            lines = []
            for ln in values.get(f.key) or []:
                row = {s.key: _value(s, _given(ln or {}, s), opts, notes) for s in f.sub}
                row["printed_name"] = str((ln or {}).get("printed_name") or (ln or {}).get("stock_item") or "")[:120]
                if row["stock_item"] is None and row["printed_name"]:
                    from inventory.models import StockItem
                    from inventory.services import match_stock

                    items = {s.name.lower(): s for s in StockItem.objects.filter(is_active=True)}
                    hit = match_stock(row["printed_name"], items)
                    if hit is not None:
                        row["stock_item"] = str(hit.id)
                        notes[:] = [x for x in notes if row["printed_name"] not in x]
                lines.append(row)
            data[f.key] = lines
        else:
            data[f.key] = _value(f, _given(values, f), opts, notes)
    # Sensible defaults: the first outlet, today, the usual group.
    if "location" in data and not data["location"] and opts["location"]:
        data["location"] = opts["location"][0]["id"]
    today = timezone.localdate().isoformat()
    for k in ("spent_on", "invoice_date", "starts_on"):
        if k in data and not data[k]:
            data[k] = today
    if kind.key == "expense" and not data.get("category"):
        group = str(values.get("group") or values.get("expense_group") or "admin").lower()
        hit = next((c for c in opts["expense_category"] if c["group"] == group), None) or (
            opts["expense_category"][0] if opts["expense_category"] else None)
        data["category"] = hit["id"] if hit else None
    if kind.key == "stock_purchase" and data.get("post_now") is None:
        data["post_now"] = True
    if kind.key == "offer" and data.get("code"):
        data["code"] = re.sub(r"\s+", "", data["code"]).upper()[:20]
    return data, notes


def _title(kind: Kind, data: dict, opts: dict) -> str:
    def label(ref, v):
        return next((o["label"] for o in opts.get(ref, []) if o["id"] == v), "")
    if kind.key == "expense":
        return f"{data.get('vendor') or 'Expense'} · ₹{(data.get('amount_paise') or 0) / 100:,.0f}"
    if kind.key == "stock_purchase":
        total = sum((ln.get("amount_paise") or 0) + (ln.get("gst_paise") or 0) for ln in data.get("lines") or [])
        return f"{label('supplier', data.get('supplier')) or 'Purchase'} · {len(data.get('lines') or [])} items · ₹{total / 100:,.0f}"
    if kind.key == "menu_item":
        return f"{data.get('name') or 'Item'} · ₹{(data.get('price_paise') or 0) / 100:,.0f}"
    if kind.key == "team_member":
        return f"{data.get('name') or 'Someone'} · {label('role', data.get('role_id')) or 'role?'}"
    if kind.key == "wastage":
        return f"{label('stock_item', data.get('stock_item')) or 'Stock'} · {data.get('qty') or '?'}"
    return str(data.get("name") or data.get("title") or data.get("code") or data.get("phone") or kind.label)[:200]


# ---- approving: through the same API the screens use ---------------------------------------------------------------

def _body(kind: Kind, data: dict) -> dict:
    d = {k: v for k, v in data.items() if v not in (None, "")}
    if kind.key == "stock_purchase":
        d.pop("post_now", None)
        d["lines"] = [{k: v for k, v in ln.items() if k != "printed_name" and v not in (None, "")}
                      for ln in data.get("lines") or []]
    elif kind.key == "customer" and d.get("birthday"):
        m = re.match(r"\s*(\d{1,2})\D+(\d{1,2})", str(d.pop("birthday")))
        if m:
            d["birthday_day"], d["birthday_month"] = int(m.group(1)), int(m.group(2))
    elif kind.key == "team_member":
        loc = d.pop("location", None)
        d["all_locations"] = not loc
        if loc:
            d["location_ids"] = [loc]
    elif kind.key == "menu_item" and "tax_bp" in d:
        d["tax_bp"] = int(d["tax_bp"])
    elif kind.key == "offer" and d.get("kind") == "flat" and "value" in d:
        d["value"] = int(round(float(d["value"]) * 100))
    elif kind.key == "task" and d.get("due_at") and len(str(d["due_at"])) == 5:  # "18:00" means today
        d["due_at"] = timezone.make_aware(datetime.combine(date.today(), datetime.strptime(d["due_at"], "%H:%M").time())
                                          ).isoformat()
    elif kind.key == "table":
        d.setdefault("kind", "table")
    return d


def _internal(request, method: str, path: str, body=None, files: dict | None = None) -> tuple[int, dict]:
    """Call one of our own endpoints as this person (same permissions, rules and audit as the screen)."""
    from django.urls import resolve
    from rest_framework.test import APIRequestFactory, force_authenticate

    factory = APIRequestFactory()
    headers = {"HTTP_X_TENANT_ID": str(request.membership.tenant_id)}
    if files:
        req = factory.post(path, files, format="multipart", **headers)
    else:
        req = factory.generic(method, path, json.dumps(body or {}), content_type="application/json", **headers)
    force_authenticate(req, user=request.user, token=request.auth)
    match = resolve(path)
    from django.db import IntegrityError

    try:
        with transaction.atomic():  # a refused save rolls back only itself
            resp = match.func(req, *match.args, **match.kwargs)
    except IntegrityError:
        return 400, {"name": ["Something with this name already exists (it may be hidden). Use another name."]}
    if hasattr(resp, "render"):
        resp.render()
    try:
        payload = json.loads(resp.content or b"{}")
    except ValueError:
        payload = {}
    return resp.status_code, payload


def approve(draft, request, data: dict | None = None):
    """Save the draft for real. Returns the draft with its result, or raises ValidationError with field errors."""
    from .models import EntryDraft

    if draft.status != EntryDraft.Status.DRAFT:
        raise ValidationError({"detail": "This draft was already saved or discarded."})
    kind = KINDS[draft.kind]
    if data is not None:
        draft.data = data
        draft.title = _title(kind, data, options(frozenset()))
    if kind.perm not in request.perms:
        raise ValidationError({"detail": f"Your role can't add a {kind.label.lower()}."})
    status, out = _internal(request, "POST", kind.path, _body(kind, draft.data))
    existing = out.get("existing") if isinstance(out, dict) else None
    if status == 409 and kind.key == "customer" and isinstance(existing, dict) and existing.get("id"):
        # Already a customer (same number or email): nothing to fix. Use their record, and say so plainly.
        draft.status, draft.result_id = EntryDraft.Status.SAVED, str(existing["id"])
        draft.error = {}
        draft.note = (f"Already a customer: {existing.get('name') or 'saved'} "
                      f"({existing.get('phone') or existing.get('email') or ''}). Their record was used.")[:300]
        draft.decided_by, draft.decided_at = request.membership, timezone.now()
        draft.save()
        return draft
    if status >= 400:
        draft.error = out
        draft.save(update_fields=["data", "error", "updated_at"])
        raise ValidationError({"detail": _first_error(out), "errors": out})
    new_id = str(out.get("id") or (out.get("order") or {}).get("id") or "")
    if kind.key == "stock_purchase" and draft.data.get("post_now") and new_id:
        _internal(request, "POST", f"/api/inventory/purchases/{new_id}/post/")
    if draft.file and new_id and kind.key in ("expense", "stock_purchase"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        draft.file.open("rb")
        upload = SimpleUploadedFile(draft.file.name.rsplit("/", 1)[-1], draft.file.read(),
                                    content_type=_guess_type(draft.file.name))
        if kind.key == "expense":
            _internal(request, "POST", f"/api/money/expenses/{new_id}/receipt/", files={"receipt": upload})
        else:
            _internal(request, "POST", f"/api/inventory/purchases/{new_id}/attach/", files={"file": upload})
    draft.status, draft.result_id, draft.error = EntryDraft.Status.SAVED, new_id, {}
    if kind.key == "expense" and isinstance(out, dict) and out.get("budget_warning"):
        draft.note = str(out["budget_warning"])[:300]  # the group is now over its monthly budget: say so on the card
    draft.decided_by, draft.decided_at = request.membership, timezone.now()
    draft.save()
    return draft


def _guess_type(name: str) -> str:
    n = name.lower()
    return ("application/pdf" if n.endswith(".pdf") else "image/png" if n.endswith(".png")
            else "image/webp" if n.endswith(".webp") else "image/jpeg")


def _first_error(out) -> str:
    if isinstance(out, dict):
        for k, v in out.items():
            msg = _first_error(v)
            if msg:
                return msg if k in ("detail", "non_field_errors") else f"{k.replace('_', ' ')}: {msg}"
    if isinstance(out, list) and out:
        return _first_error(out[0])
    return str(out) if out else ""
