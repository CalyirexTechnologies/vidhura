"""Things the AI can offer to do. A tool call only creates a PendingAction; a person confirms it in the app."""

import re
from datetime import datetime

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record
from catalog.models import Item
from metering.credits import InsufficientCredits
from resources.models import Resource

from . import operations
from .llm import AIUnavailable
from .models import PendingAction, Proposal

SCREENS = {"home": "/app", "sell": "/app/sell", "orders": "/app/orders", "catalog": "/app/catalog",
           "customers": "/app/customers", "reports": "/app/reports", "attendance": "/app/attendance",
           "floor": "/app/floor-board", "todo": "/app/todo", "ai": "/app/ai", "expenses": "/app/money",
           "kitchen": "/app/kitchen", "stock": "/app/inventory"}

TOOLS = [
    {"name": "mark_sold_out",
     "description": "Offer to mark an item sold out for today, or back on sale. Happens only after the person confirms.",
     "input_schema": {"type": "object", "properties": {
         "item": {"type": "string", "description": "Item name, e.g. 'masala dosa'"},
         "sold_out": {"type": "boolean"}}, "required": ["item", "sold_out"]}},
    {"name": "set_table_status",
     "description": "Offer to change a table, chair or room: ready (cleaned), in_use (customer seated) or "
                    "needs_cleaning. Happens only after the person confirms.",
     "input_schema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "e.g. 'Table 4' or 'Chair 2'"},
         "status": {"type": "string", "enum": ["ready", "in_use", "needs_cleaning"]}}, "required": ["name", "status"]}},
    {"name": "apply_proposal",
     "description": "Offer to apply one of the open proposals (see open_proposals). Happens only after the person "
                    "confirms.",
     "input_schema": {"type": "object", "properties": {
         "title": {"type": "string", "description": "Words from the proposal's title"}}, "required": ["title"]}},
    {"name": "add_task",
     "description": "Offer to add a to-do task (or a reminder), for today unless another day is said, and for a team "
                    "member when one is named ('a task for Meena'). Happens only after the person confirms.",
     "input_schema": {"type": "object", "properties": {
         "title": {"type": "string"}, "due_time": {"type": "string", "description": "HH:MM, optional"},
         "due_date": {"type": "string", "description": "YYYY-MM-DD, only for another day ('next week'): optional"},
         "assignee": {"type": "string", "description": "The team member it is for, by name: optional"}},
         "required": ["title"]}},
    {"name": "draft_purchase_order",
     "description": "Offer to draft a purchase order for what is out of stock or running low, for one supplier "
                    "(by name) or the supplier with the most to order. Happens only after the person confirms; "
                    "the order is then ready to send on WhatsApp.",
     "input_schema": {"type": "object", "properties": {
         "supplier": {"type": "string", "description": "Supplier name, optional"}}}},
    {"name": "create_bill",
     "description": "Make a real bill (kept open) for a table or a customer from what the person dictates, e.g. 'bill for table 4: two masala dosa and a filter coffee'. Happens only after they say yes. Use in focus mode and whenever they ask you to create or start a bill.",
     "input_schema": {"type": "object", "properties": {
         "items": {"type": "array", "items": {"type": "object", "properties": {
             "name": {"type": "string"}, "qty": {"type": "number"}}, "required": ["name"]}},
         "table": {"type": "string"}, "guests": {"type": "integer"}, "phone": {"type": "string"}},
         "required": ["items"]}},
    {"name": "take_payment",
     "description": "Take payment for an open bill (by its table, or the latest open bill) in cash, UPI or card, once the money is received. Happens only after they say yes.",
     "input_schema": {"type": "object", "properties": {
         "table": {"type": "string"}, "bill": {"type": "string", "description": "Bill number, optional"},
         "method": {"type": "string", "enum": ["cash", "upi", "card"]}}, "required": ["method"]}},
    {"name": "send_bill",
     "description": "Send a paid bill to the customer on WhatsApp or by email: the bill named (its number or its table), "
                    "else the bill this person just settled. Happens only after they say yes.",
     "input_schema": {"type": "object", "properties": {
         "bill": {"type": "string", "description": "Bill number, if said"},
         "table": {"type": "string", "description": "The table (or chair, room) the bill is on, if said"},
         "phone": {"type": "string"}, "email": {"type": "string"}}}},
    {"name": "fill_bill",
     "description": "When the person dictates an order or a bill (items and how many, maybe a table, how many guests, the customer's phone), put it on the Sell screen's bill. Nothing is charged: the cashier checks it and takes payment. Use the menu's item names.",
     "input_schema": {"type": "object", "properties": {
         "items": {"type": "array", "items": {"type": "object", "properties": {
             "name": {"type": "string"}, "qty": {"type": "number"}, "note": {"type": "string"}},
             "required": ["name"]}},
         "table": {"type": "string", "description": "e.g. Table 3"},
         "guests": {"type": "integer"}, "phone": {"type": "string"}},
         "required": ["items"]}},
    {"name": "prepare_records",
     "description": "When the person gives you things to RECORD (expenses paid, stock bought, new menu items or prices, customers, staff to add, suppliers, regular bills, offer codes, tasks, tables, wastage), prepare drafts in the right place. Nothing is saved: the person checks, edits and approves each draft on the review screen.",
     "input_schema": {"type": "object", "properties": {
         "what": {"type": "string", "description": "Everything they said to record, in full, with numbers"}},
         "required": ["what"]}},
    {"name": "open_screen",
     "description": "Open a screen of the app for the person.",
     "input_schema": {"type": "object", "properties": {
         "screen": {"type": "string", "enum": list(SCREENS)}}, "required": ["screen"]}},
    *operations.TOOLS,  # everything else in the app, through its own API (find, read, prepare)
]
NAMES = {t["name"] for t in TOOLS}


def _pending(kind, summary, params, membership) -> dict:
    action = PendingAction.objects.create(kind=kind, summary=summary, params=params, requested_by=membership)
    return {"status": "waiting_for_confirmation", "action_id": str(action.id), "summary": summary,
            "note": "It has not happened yet. Ask for a yes (they can say yes or tap Yes)."}


def run(name: str, args: dict, *, membership, created: list) -> dict:
    args = args or {}
    if name in operations.NAMES:
        return operations.run(name, args, membership=membership, created=created)
    if name in ("create_bill", "take_payment", "send_bill"):
        return _bill_action(name, args, membership, created)
    if name == "fill_bill":
        return _fill_bill(args, created)
    if name == "prepare_records":
        from . import entry

        try:
            drafts = entry.read(text=args.get("what") or "", membership=membership, perms=frozenset(), source="chat")
        except ValidationError as exc:
            return {"error": str(exc.detail.get("detail", exc.detail) if isinstance(exc.detail, dict) else exc.detail)}
        except (AIUnavailable, InsufficientCredits):
            # Drafts need the reading model; one record can still be done through the app's own operations.
            return {"error": "Drafts can't be made right now. For one or two records, use find_operations and "
                             "prepare_operation instead."}
        batch = str(drafts[0].batch) if drafts else ""
        created.append({"drafts": [{"id": str(d.id), "kind": d.kind, "title": d.title} for d in drafts],
                        "review": f"/app/add?batch={batch}"})
        return {"status": "drafts_ready", "drafts": [f"{d.title} ({d.kind.replace('_', ' ')})" for d in drafts],
                "note": "Nothing is saved yet. Tell the person to tap Review to check and approve them."}
    if name == "open_screen":
        href = SCREENS.get(args.get("screen", ""), "/app")
        created.append({"navigate": href})
        return {"status": "opening", "href": href}
    if name == "mark_sold_out":
        item = Item.objects.filter(is_active=True, name__icontains=(args.get("item") or "").strip()).first()
        if item is None:
            return {"error": f"No item matches '{args.get('item')}'."}
        out = bool(args.get("sold_out", True))
        r = _pending(PendingAction.Kind.SOLD_OUT, f"Mark {item.name} {'sold out for today' if out else 'back on sale'}",
                     {"item_id": str(item.id), "sold_out": out}, membership)
    elif name == "set_table_status":
        wanted = (args.get("name") or "").strip()
        res = (Resource.objects.filter(is_active=True, name__iexact=wanted).first()
               or Resource.objects.filter(is_active=True, name__icontains=wanted).first())
        if res is None:
            return {"error": f"No table, chair or room called '{wanted}'."}
        words = {"ready": "ready (cleaned)", "in_use": "in use", "needs_cleaning": "needs cleaning"}
        status = args.get("status", "ready")
        r = _pending(PendingAction.Kind.TABLE_STATUS, f"Set {res.name} to {words.get(status, status)}",
                     {"resource_id": str(res.id), "status": status}, membership)
    elif name == "apply_proposal":
        p = Proposal.objects.filter(status="open", title__icontains=(args.get("title") or "").strip()).first()
        if p is None:
            return {"error": "No open proposal matches that."}
        summary = f"Apply: {p.title}"
        if p.kind == Proposal.Kind.WIN_BACK:
            # It sends a WhatsApp offer: say to whom before the yes.
            n = len((p.payload or {}).get("customer_ids") or [])
            summary += f" (sends a WhatsApp offer to {n} customers who agreed to offers)"
        r = _pending(PendingAction.Kind.APPLY_PROPOSAL, summary, {"proposal_id": str(p.id)}, membership)
        if p.kind == Proposal.Kind.WIN_BACK:
            r["sends_messages"] = "whatsapp"
            r["note"] += " Say who will get the WhatsApp message before asking."
    elif name == "draft_purchase_order":
        from inventory.services import suggestions

        wanted = (args.get("supplier") or "").strip().lower()
        groups = [g for g in suggestions() if g["supplier"]]
        group = next((g for g in groups if wanted and wanted in g["supplier_name"].lower()), None) or (
            None if wanted else (groups[0] if groups else None))
        if group is None:
            return {"error": "Nothing is running low" + (f" from {args.get('supplier')}" if wanted else "") + ", so "
                             "there is no suggested order to draft.",
                    "note": "Say so. If they say what to order (items and quantities), make the order with "
                            "prepare_operation inventory_orders_create (ids from read inventory_suppliers_list and "
                            "inventory_items_list), then 'Shall I?'."}
        names = ", ".join(ln["name"] for ln in group["lines"][:4]) + ("…" if len(group["lines"]) > 4 else "")
        r = _pending(PendingAction.Kind.DRAFT_PO,
                     f"Draft an order to {group['supplier_name']}: {names} (about ₹{group['total_paise'] / 100:,.0f})",
                     {"supplier_id": group["supplier"]}, membership)
    elif name == "add_task":
        title = (args.get("title") or "").strip()[:160]
        if not title:
            return {"error": "The task needs a title."}
        due = args.get("due_time") or ""
        day = str(args.get("due_date") or "")[:10]
        if day:
            try:
                day = datetime.strptime(day, "%Y-%m-%d").date().isoformat()
            except ValueError:
                return {"error": "due_date must be YYYY-MM-DD."}
        member, who = None, str(args.get("assignee") or "").strip()
        if who:
            from tenancy.models import Membership

            found = list(Membership.objects.filter(user__name__icontains=who).select_related("user")[:3])
            if len(found) != 1:
                return {"error": f"{'No one' if not found else 'More than one person'} on the team matches '{who}'.",
                        "note": "Ask which team member it is for (or add it without a name)."}
            member = found[0]
        when = " ".join(x for x in (f"on {day}" if day else "", f"by {due}" if due else "") if x)
        r = _pending(PendingAction.Kind.ADD_TASK,
                     f"Add task{f' for {member.user.name}' if member else ''}: {title}{f' {when}' if when else ''}",
                     {"title": title, "due_time": due, "due_date": day,
                      "assignee_member": str(member.id) if member else ""}, membership)
    else:
        return {"error": f"Unknown action {name}"}
    created.append({"action_id": r["action_id"], "summary": r["summary"]})
    return r


def confirm(action: PendingAction, membership, perms, location_ids=None) -> PendingAction:
    """Do it now, with the confirming person's own permissions."""
    if action.status != PendingAction.Status.PENDING:
        raise ValidationError({"detail": "This was already decided."})
    if action.kind == PendingAction.Kind.API_OPERATION:
        return operations.confirm(action, membership)  # the app's own view checks the permission
    p = action.params
    if action.kind == PendingAction.Kind.SOLD_OUT:
        if not ({"catalog.items.manage", "sales.checkout.use"} & set(perms)):
            raise PermissionDenied("Your role cannot change what is on sale.")
        item = Item.objects.get(id=p["item_id"])
        item.sold_out_on = timezone.localdate() if p["sold_out"] else None
        item.save(update_fields=["sold_out_on", "updated_at"])
    elif action.kind == PendingAction.Kind.TABLE_STATUS:
        if "resources.turnover.mark" not in perms:
            raise PermissionDenied("Your role cannot change table status.")
        from resources.services import transition

        transition(Resource.objects.get(id=p["resource_id"]), p["status"], membership, perms)
    elif action.kind == PendingAction.Kind.APPLY_PROPOSAL:
        if "ai.proposals.approve" not in perms:
            raise PermissionDenied("Your role cannot apply proposals.")
        from . import actions as proposal_actions

        proposal_actions.apply(Proposal.objects.get(id=p["proposal_id"]), membership)
    elif action.kind == PendingAction.Kind.ADD_TASK:
        if "tasks.items.manage" not in perms:
            raise PermissionDenied("Your role cannot add tasks.")
        from tasks.models import Task
        from tenancy.models import Location

        locations = Location.objects.filter(is_active=True)
        if location_ids is not None:
            locations = locations.filter(id__in=location_ids)
        due = None
        day = datetime.strptime(p["due_date"], "%Y-%m-%d").date() if p.get("due_date") else timezone.localdate()
        if p.get("due_time") or p.get("due_date"):
            try:
                at = datetime.strptime(p.get("due_time") or "10:00", "%H:%M").time()
                due = timezone.make_aware(datetime.combine(day, at))
            except ValueError:
                due = None
        # As the To-do screen adds one: on today's list (open one-off tasks carry over) and due when it was said.
        task = Task.objects.create(kind=Task.Kind.ONE_OFF, title=p["title"], location=locations.order_by("created_at").first(),
                                   run_date=timezone.localdate(), due_at=due, created_by=membership,
                                   assignee_member_id=p.get("assignee_member") or None)
        task.items.create(position=0, text=p["title"])
        action.params = {**p, "task": str(task.id)}
        action.save(update_fields=["params", "updated_at"])
        record("task.created", entity=task, summary=f"Task added: {task.title}")
    elif action.kind in (PendingAction.Kind.HOLD_BILL, PendingAction.Kind.SETTLE_BILL, PendingAction.Kind.SEND_BILL):
        _confirm_bill_action(action, membership, perms, location_ids)
    elif action.kind == PendingAction.Kind.DRAFT_PO:
        if "inventory.stock.manage" not in perms:
            raise PermissionDenied("Your role cannot order stock.")
        from inventory.models import Supplier
        from inventory.services import create_order, suggestions
        from tenancy.models import Location

        locations = Location.objects.filter(is_active=True).order_by("created_at")
        if location_ids is not None:
            locations = locations.filter(id__in=location_ids)
        location = locations.first()
        group = next((g for g in suggestions([str(location.id)] if location else None)
                      if g["supplier"] == p["supplier_id"]), None)
        if location is None or group is None:
            raise ValidationError({"detail": "Nothing needs ordering from this supplier now."})
        po = create_order(Supplier.objects.get(id=p["supplier_id"]), location,
                          [{"stock_item": ln["stock_item"], "qty": ln["qty"]} for ln in group["lines"]], membership)
        action.summary = f"{action.summary}. Order #{po.number} is ready to send."[:300]
    else:
        raise ValidationError({"detail": "Unknown action."})
    action.status, action.result, action.decided_at = PendingAction.Status.DONE, action.summary, timezone.now()
    action.save()
    record("ai.action_confirmed", entity=action, summary=f"Confirmed AI action: {action.summary}")
    return action


def cancel(action: PendingAction) -> PendingAction:
    if action.status != PendingAction.Status.PENDING:
        raise ValidationError({"detail": "This was already decided."})
    action.status, action.decided_at = PendingAction.Status.CANCELLED, timezone.now()
    action.save()
    return action


def _words_of(text: str) -> set[str]:
    """'Women's haircuts' → {'women', 'haircut'}: the words of a name, for matching it however it is said."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower().replace("'s", "")):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if w not in ("a", "an", "the", "of", "for", "and", "with"):
            out.add(w)
    return out


def _match_item(name: str, items: list):
    n = " ".join((name or "").lower().split())
    if not n:
        return None
    exact = [i for i in items if i.name.lower() == n]
    if exact:
        return exact[0]
    singular = n[:-1] if n.endswith("s") else n
    part = [i for i in items if singular in i.name.lower() or i.name.lower() in n]
    if part:
        return min(part, key=lambda i: abs(len(i.name) - len(n)))
    # The same words in another order ("women's haircut" is "Haircut (women)"): every word said is in the name.
    said = _words_of(n)
    words = [(i, _words_of(i.name)) for i in items]
    full = [(i, w) for i, w in words if said and said <= w]
    return min(full, key=lambda iw: len(iw[1]))[0] if full else None


def _fill_bill(args: dict, created: list) -> dict:
    """Turn a spoken order into lines for the Sell screen (the till applies them; nothing is charged here)."""
    items = list(Item.objects.filter(is_active=True))
    lines, missing = [], []
    for row in args.get("items") or []:
        item = _match_item(row.get("name") or "", items)
        if item is None:
            missing.append(row.get("name") or "?")
            continue
        try:
            qty = max(1, int(round(float(row.get("qty") or 1))))
        except (TypeError, ValueError):
            qty = 1
        sold_out = item.sold_out_on == timezone.localdate()
        lines.append({"item": str(item.id), "name": item.name, "qty": qty, "note": (row.get("note") or "")[:120],
                      "price_paise": item.price_paise, "sold_out": sold_out})
    table = None
    if args.get("table"):
        wanted = str(args["table"]).strip()
        res = (Resource.objects.filter(is_active=True, name__iexact=wanted).first()
               or Resource.objects.filter(is_active=True, name__icontains=wanted).first())
        if res is None and wanted.isdigit():
            res = Resource.objects.filter(is_active=True, name__iendswith=f" {wanted}").first()
        table = {"id": str(res.id), "name": res.name} if res else None
    if not lines:
        return {"error": "None of those are on the menu" + (f": {', '.join(missing)}" if missing else "") + "."}
    created.append({"bill": {"lines": lines, "table": table, "guests": args.get("guests"),
                             "phone": (args.get("phone") or "")[:16]}})
    created.append({"navigate": "/app/sell"})
    total = sum(ln["price_paise"] * ln["qty"] for ln in lines)
    return {"status": "on_the_bill", "lines": [f"{ln['qty']} x {ln['name']}" + (" (sold out today)" if ln["sold_out"] else "")
                                               for ln in lines],
            "not_on_menu": missing, "table": table["name"] if table else None,
            "approx_total_rupees": round(total / 100), "note": "It is on the Sell screen's bill. Tell the person to "
            "check it and take payment; nothing is charged yet."}


def _find_table(name: str):
    wanted = (name or "").strip()
    if not wanted:
        return None
    res = (Resource.objects.filter(is_active=True, name__iexact=wanted).first()
           or Resource.objects.filter(is_active=True, name__icontains=wanted).first())
    if res is None and wanted.isdigit():
        res = Resource.objects.filter(is_active=True, name__iendswith=f" {wanted}").first()
    return res


def _open_bill(args: dict, membership):
    """The open bill meant: the one named (number or table), else the bill on the Focus screen, else the one this
    person is working on by voice, else their only open bill. Never some other bill silently (None: ask which)."""
    from sales.models import Order

    from . import bills

    qs = Order.objects.filter(status=Order.Status.OPEN)
    if args.get("bill"):
        return qs.filter(bill_number__iendswith=str(args["bill"]).strip()).first()
    table = _find_table(args.get("table") or "")
    if table is not None:
        return qs.filter(resource=table).order_by("-created_at").first()
    current = bills.current_bill(membership, str(args.get("_focus_bill") or ""))
    if current is not None and current.status == Order.Status.OPEN:
        return current
    mine = list(qs.filter(created_by=membership).order_by("-created_at")[:2])
    return mine[0] if len(mine) == 1 else None


def _rs(paise: int) -> str:
    return f"₹{paise / 100:,.0f}"


def _bill_to_send(args: dict, membership):
    """The bill meant by "send the bill": the one named (number or table), else the one this person just settled.
    Never some other table's latest bill. Returns (order, None) or (None, the problem in words)."""
    from datetime import timedelta

    from sales.models import Order

    if args.get("bill"):
        order = Order.objects.filter(bill_number__iendswith=str(args["bill"]).strip()).order_by("-created_at").first()
    elif args.get("table"):
        table = _find_table(args.get("table") or "")
        if table is None:
            return None, f"There's no table called '{args.get('table')}'."
        order = (Order.objects.filter(resource=table, created_at__date=timezone.localdate())
                 .exclude(status=Order.Status.VOID).order_by("-created_at").first())
        if order is None:
            return None, f"{table.name} has no bill today."
    else:
        from . import bills

        # The bill on the Focus screen (or the one this person is working on by voice), else the one they just
        # settled by voice, else their only bill paid in the last half hour. Never another bill silently.
        recent = timezone.now() - timedelta(minutes=30)
        order = bills.current_bill(membership, str(args.get("_focus_bill") or ""))
        if order is None:
            settled = (PendingAction.objects.filter(kind=PendingAction.Kind.SETTLE_BILL,
                                                    status=PendingAction.Status.DONE, requested_by=membership,
                                                    decided_at__gte=recent).order_by("-decided_at").first())
            order = Order.objects.filter(id=(settled.params or {}).get("order")).first() if settled else None
        if order is None:
            paid = list(Order.objects.filter(status=Order.Status.PAID, created_by=membership, paid_at__gte=recent)
                        .order_by("-paid_at")[:2])
            order = paid[0] if len(paid) == 1 else None
        if order is None:
            return None, "Which bill? Say its table or bill number."
    if order is None:
        return None, "I couldn't find that bill."
    where = order.resource.name if order.resource_id else "That bill"
    if order.status == Order.Status.OPEN:
        return None, f"{where}'s bill isn't paid yet ({_rs(order.total_paise)}). Take payment first?"
    if order.status != Order.Status.PAID:
        return None, f"{where}'s bill was cancelled."
    return order, None


def _bill_action(name: str, args: dict, membership, created: list) -> dict:
    if name == "create_bill":
        items = list(Item.objects.filter(is_active=True))
        lines, missing = [], []
        for row in args.get("items") or []:
            item = _match_item(row.get("name") or "", items)
            if item is None:
                missing.append(row.get("name") or "?")
                continue
            try:
                qty = max(1, int(round(float(row.get("qty") or 1))))
            except (TypeError, ValueError):
                qty = 1
            lines.append({"item": str(item.id), "name": item.name, "qty": qty, "price_paise": item.price_paise})
        if not lines:
            return {"error": "None of those are on the menu" + (f": {', '.join(missing)}" if missing else "") + "."}
        table = _find_table(args.get("table") or "")
        total = sum(ln["price_paise"] * ln["qty"] for ln in lines)
        what = ", ".join(f"{ln['qty']} × {ln['name']}" for ln in lines)
        summary = f"Bill for {table.name if table else 'a customer'}: {what} (about {_rs(total)})"
        r = _pending(PendingAction.Kind.HOLD_BILL, summary[:200], {
            "lines": lines, "table": str(table.id) if table else None, "table_name": table.name if table else "",
            "guests": args.get("guests"), "phone": (args.get("phone") or "")[:16], "approx_total_paise": total},
            membership)
        if missing:
            r["not_on_menu"] = missing
    elif name == "take_payment":
        order = _open_bill(args, membership)
        if order is None:
            return {"error": "There's no open bill for that."}
        method = args.get("method") if args.get("method") in ("cash", "upi", "card") else "cash"
        where = order.resource.name if order.resource_id else (order.bill_number or "the open bill")
        r = _pending(PendingAction.Kind.SETTLE_BILL, f"Take {_rs(order.total_paise)} by {method.upper() if method != 'cash' else 'cash'} for {where}",
                     {"order": str(order.id), "method": method, "total_paise": order.total_paise}, membership)
    else:
        order, problem = _bill_to_send(args, membership)
        if order is None:
            return {"error": problem}
        to = (args.get("email") or "").strip() or (args.get("phone") or "").strip() or order.customer_phone
        if not to:
            return {"error": "Ask for the customer's phone number or email."}
        how = "email" if "@" in to else "WhatsApp"
        where = order.resource.name if order.resource_id else "the counter"
        r = _pending(PendingAction.Kind.SEND_BILL,
                     f"Send bill {order.bill_number} ({where}, {_rs(order.total_paise)}) on {how} to {to}",
                     {"order": str(order.id), "to": to, "table_name": order.resource.name if order.resource_id else ""},
                     membership)
    created.append({"action_id": r["action_id"], "summary": r["summary"]})
    return r


def _confirm_bill_action(action, membership, perms, location_ids) -> None:
    from sales import services as sales
    from sales.models import Order
    from tenancy.models import Location

    p = action.params
    if "sales.checkout.use" not in perms:
        raise PermissionDenied("Your role cannot bill.")
    if action.kind == PendingAction.Kind.HOLD_BILL:
        table = Resource.objects.filter(id=p.get("table")).first() if p.get("table") else None
        location = table.location if table else Location.objects.filter(
            is_active=True, **({"id__in": location_ids} if location_ids is not None else {})).order_by("created_at").first()
        order = sales.checkout(location=location, raw_lines=[{"item": ln["item"], "qty": ln["qty"]} for ln in p["lines"]],
                               membership=membership, perms=perms, hold=True, resource=table,
                               mode="dine_in" if table else "counter", covers=p.get("guests"),
                               customer_phone=p.get("phone") or "")
        p["order"], p["total_paise"] = str(order.id), order.total_paise
        action.summary = f"{action.summary.split(' (about')[0]}: {_rs(order.total_paise)}, kept open"[:200]
    elif action.kind == PendingAction.Kind.SETTLE_BILL:
        # The held bill exactly as it stands (sizes, add-ons, combo picks, an amount line's own price and GST), paid
        # through the same checkout the Sell screen's Pay uses.
        order = sales.pay_held(Order.objects.get(id=p["order"]), membership, perms, [{
            "method": p["method"],
            # A UPI QR the customer paid (Focus mode): linked like the Sell screen's.
            **({"online_payment": p["online_payment"]} if p.get("online_payment") else {})}])
        p["bill_number"] = order.bill_number
        action.summary = f"Paid: {_rs(order.total_paise)} by {p['method']} (bill {order.bill_number})"[:200]
    else:
        order = Order.objects.get(id=p["order"])
        to = p["to"]
        if "@" in to:
            out = sales.send_bill_email(order, to, membership)
            # Held means email isn't set up; failed means it was tried and refused (never called "not set up").
            failed = out.get("status") == "failed" or out.get("channel") == "failed"
            p["delivery"] = "email" if out.get("sent") else "email_failed" if failed else "email_not_configured"
            p["status"], p["status_note"] = out.get("status", ""), out.get("status_note", "")
        else:
            from messaging import wpp
            from messaging.service import wpp_live

            out = sales.send_bill(order, to, membership)
            live = wpp_live()
            # Held back by the demo allow-list, sent from the business's number, or only a link to send by hand.
            held = out.get("status") == "held" or (live and not out.get("status") and not wpp._allowed(to))
            p["delivery"] = "sent" if out.get("sent") else "held" if held else "failed" if live else "link"
            p["status"], p["status_note"] = out.get("status", ""), out.get("status_note", "")
            p["wa_url"] = out.get("wa_url", "") if p["delivery"] == "link" else ""
        p["sent"] = out.get("sent", False)
        action.summary = {"sent": f"Sent bill {order.bill_number} on WhatsApp to {to}",
                          "held": f"Held back, nothing sent to {to}: {p.get('status_note') or 'not on the demo allow-list'}",
                          "link": f"WhatsApp link ready for {to} (not sent)",
                          "failed": f"WhatsApp couldn't send bill {order.bill_number} to {to}",
                          "email": f"Emailed bill {order.bill_number} to {to}",
                          "email_not_configured": f"Email isn't set up: bill {order.bill_number} not sent to {to}",
                          "email_failed": f"Bill {order.bill_number} not emailed to {to}: "
                                          f"{p.get('status_note') or 'it was refused'}",
                          }[p["delivery"]][:200]
    action.params = p
