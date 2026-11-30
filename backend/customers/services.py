"""Customer upkeep: find-or-create from a bill, stats from paid bills, segments, and the udhaar ledger."""

from datetime import timedelta

from django.db.models import Count, Max, Min, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record
from core.validators import normalize_phone

from .models import Customer, CustomerPhone, CustomerService, KhataEntry

BIG_SPENDER_PAISE = 5_000_00  # ₹5,000 lifetime spend


def pretty_phone(e164: str) -> str:
    """+919876543210 -> +91 98765 43210"""
    if len(e164 or "") == 13 and e164.startswith("+91"):
        return f"+91 {e164[3:8]} {e164[8:]}"
    return e164 or ""


def owner_of(e164: str, exclude: Customer | None = None) -> Customer | None:
    """The customer a number belongs to in this business: as their main number or as one of their other numbers."""
    main = Customer.objects.filter(phone=e164)
    other = CustomerPhone.objects.filter(phone=e164).select_related("customer")
    if exclude is not None:
        main, other = main.exclude(id=exclude.id), other.exclude(customer_id=exclude.id)
    found = main.first()
    if found is None:
        link = other.first()
        found = link.customer if link else None
    return found


def by_phone(raw: str) -> Customer | None:
    """Find a customer by any of their numbers, however it was typed. None when it isn't a valid number."""
    try:
        return owner_of(normalize_phone(raw))
    except Exception:  # noqa: BLE001
        return None


def duplicate_of(*, phones: list[str], email: str = "", exclude: Customer | None = None) -> tuple[Customer, str] | None:
    """An existing customer with any of these numbers (already normalised) or this email: (customer, what matched)."""
    for e164 in phones:
        found = owner_of(e164, exclude)
        if found is not None:
            return found, f"number {pretty_phone(e164)}"
    email = (email or "").strip()
    if email:
        qs = Customer.objects.filter(email__iexact=email)
        if exclude is not None:
            qs = qs.exclude(id=exclude.id)
        found = qs.first()
        if found is not None:
            return found, f"email {email.lower()}"
    return None


def duplicate_words(customer: Customer, what: str) -> str:
    who = customer.name or pretty_phone(customer.phone)
    return f"{who} is already a customer with the {what}. Open their record instead of adding them again."


def numbers(customer: Customer) -> list[dict]:
    """Every number, the main one first: what "the first number" and "the second number" mean."""
    out = [{"phone": customer.phone, "label": "main", "primary": True, "position": 1}]
    for i, p in enumerate(customer.other_phones.all(), start=2):
        out.append({"phone": p.phone, "label": p.label, "primary": False, "position": i})
    return out


def _normalise_all(main: str, others: list[tuple[str, str]]) -> tuple[str, list[tuple[str, str]]]:
    try:
        main = normalize_phone(main)
    except Exception as exc:  # noqa: BLE001
        raise ValidationError({"phone": "Enter a valid phone number."}) from exc
    clean, seen = [], {main}
    for raw, label in others:
        try:
            e164 = normalize_phone(raw)
        except Exception as exc:  # noqa: BLE001
            raise ValidationError({"other_phones": f"{raw} isn't a valid phone number."}) from exc
        if e164 in seen:
            continue  # the same number twice is kept once
        seen.add(e164)
        label = label if label in CustomerPhone.Label.values else CustomerPhone.Label.MOBILE
        clean.append((e164, label))
    return main, clean


def set_numbers(customer: Customer, main: str, others: list[tuple[str, str]]) -> Customer:
    """Save a customer's main number and other numbers together. A number another customer has is refused."""
    main, clean = _normalise_all(main, others)
    dupe = duplicate_of(phones=[main, *[p for p, _ in clean]], exclude=customer if customer.pk else None)
    if dupe:
        raise ValidationError({"detail": duplicate_words(*dupe)})
    if customer.phone != main:
        customer.phone = main
        customer.save(update_fields=["phone", "updated_at"])
    keep = {p for p, _ in clean}
    customer.other_phones.exclude(phone__in=keep).delete()
    for position, (e164, label) in enumerate(clean, start=1):
        CustomerPhone.objects.update_or_create(customer=customer, phone=e164,
                                               defaults={"label": label, "position": position})
    return customer


def add_number(customer: Customer, phone: str, label: str = "mobile", *, primary: bool = False) -> Customer:
    """Add another number; with primary, it becomes the main number and the old main number is kept as another."""
    others = [(p.phone, p.label) for p in customer.other_phones.all()]
    if primary:
        return set_numbers(customer, phone, [(customer.phone, CustomerPhone.Label.MOBILE), *others])
    return set_numbers(customer, customer.phone, [*others, (phone, label)])


def remove_number(customer: Customer, phone: str) -> Customer:
    try:
        e164 = normalize_phone(phone)
    except Exception as exc:  # noqa: BLE001
        raise ValidationError({"phone": "Enter a valid phone number."}) from exc
    others = [(p.phone, p.label) for p in customer.other_phones.all()]
    if e164 == customer.phone:
        if not others:
            raise ValidationError({"phone": "This is their only number. Add another one first."})
        return set_numbers(customer, others[0][0], others[1:])
    if e164 not in {p for p, _ in others}:
        raise ValidationError({"phone": "That isn't one of this customer's numbers."})
    return set_numbers(customer, customer.phone, [(p, lbl) for p, lbl in others if p != e164])


def ready_for(customer: Customer) -> list[str]:
    """What this customer can be used for straight away (they are saved, so billing always)."""
    from loyalty.models import Program

    out = ["billing", "udhaar"]
    if customer.phone:
        out.append("whatsapp")
    if customer.email:
        out.append("email")
    if Program.objects.filter(is_active=True).exists():
        out.append("loyalty")
    if customer.marketing_opt_in:
        out.append("offers")
    return out


def link_service(customer: Customer, item, *, source: str = "manual", location=None, note: str = ""):
    link, created = CustomerService.objects.get_or_create(
        customer=customer, item=item, defaults={"source": source, "location": location, "note": note[:200]})
    if not created and note and link.note != note:
        link.note = note[:200]
        link.save(update_fields=["note", "updated_at"])
    if created:
        record("customer.service_linked", entity=customer,
               summary=f"{customer.name or customer.phone} linked to {item.name}")
    return link, created


def _link_billed_services(customer: Customer) -> None:
    """Services the customer has paid for on a bill are theirs: linked on their own, with how often and when last."""
    from django.db import transaction

    from sales.models import Order, OrderLine

    try:
        with transaction.atomic():  # never let this stop a bill
            rows = (OrderLine.objects.filter(order__customer=customer, order__status=Order.Status.PAID,
                                             item__kind="service")
                    .values("item_id").annotate(n=Count("order_id", distinct=True), last=Max("order__paid_at")))
            for row in rows:
                link, created = CustomerService.objects.get_or_create(
                    customer=customer, item_id=row["item_id"],
                    defaults={"source": CustomerService.Source.BILLING, "location": customer.home_location})
                link.times, link.last_used_at = row["n"], row["last"]
                link.save(update_fields=["times", "last_used_at", "updated_at"])
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger("customers").warning("Couldn't link billed services for %s", customer.pk, exc_info=True)


def find_or_create(phone: str, name: str = "", *, opt_in: bool | None = None, source: str = "billing",
                   location=None) -> Customer:
    """The customer with this number (main or other), or a new one, linked to where they came from."""
    try:
        e164 = normalize_phone(phone)
    except Exception as exc:  # noqa: BLE001 - Django's ValidationError -> API error
        raise ValidationError({"customer_phone": "Enter a valid phone number."}) from exc
    existing = owner_of(e164)
    if existing is not None:
        customer, created = existing, False
    else:
        customer, created = Customer.objects.get_or_create(
            phone=e164, defaults={"name": name.strip(), "source": source, "home_location": location})
    changed = []
    if name.strip() and not customer.name:
        customer.name = name.strip()
        changed.append("name")
    if opt_in is not None and customer.marketing_opt_in is None:
        customer.marketing_opt_in = opt_in
        customer.consent_source = Customer.ConsentSource.COUNTER
        customer.consent_at = timezone.now()
        changed += ["marketing_opt_in", "consent_source", "consent_at"]
    if changed and not created:
        customer.save(update_fields=[*changed, "updated_at"])
    elif changed:
        customer.save()
    return customer


def recalc(customer: Customer) -> Customer:
    """Visits and spend come from paid bills only (voided bills drop out)."""
    from sales.models import Order

    agg = Order.objects.filter(customer=customer, status=Order.Status.PAID).aggregate(
        visits=Count("id"), spend=Sum("total_paise"), refunded=Sum("refunded_paise"),
        first=Min("paid_at"), last=Max("paid_at"),
    )
    customer.visits = agg["visits"] or 0
    customer.spend_paise = (agg["spend"] or 0) - (agg["refunded"] or 0)
    customer.first_visit_at = agg["first"]
    customer.last_visit_at = agg["last"]
    fields = ["visits", "spend_paise", "first_visit_at", "last_visit_at", "updated_at"]
    if customer.home_location_id is None:  # added without an outlet: they belong to the outlet of their first bill
        first = (Order.objects.filter(customer=customer, status=Order.Status.PAID).order_by("paid_at")
                 .values_list("location_id", flat=True).first())
        if first:
            customer.home_location_id = first
            fields.append("home_location")
    customer.save(update_fields=fields)
    _link_billed_services(customer)
    return customer


def segment(customer: Customer, today=None) -> str:
    """lapsed > 60 days; slipping > 30 days with 3+ visits; new ≤ 2 visits within 30 days; regular 8+ visits."""
    today = today or timezone.localdate()
    if not customer.last_visit_at:
        return "prospect"
    days = (today - timezone.localtime(customer.last_visit_at).date()).days
    if days > 60:
        return "lapsed"
    if days > 30 and customer.visits >= 3:
        return "slipping"
    if customer.visits <= 2:
        return "new"
    if customer.visits >= 8:
        return "regular"
    return "occasional"


def flags(customer: Customer, today=None) -> list[str]:
    today = today or timezone.localdate()
    out = []
    if customer.spend_paise >= BIG_SPENDER_PAISE:
        out.append("big_spender")
    if customer.birthday_day and customer.birthday_month:
        for offset in range(8):
            d = today + timedelta(days=offset)
            if d.day == customer.birthday_day and d.month == customer.birthday_month:
                out.append("birthday_week")
                break
    return out


def due_back(min_visits: int = 2, after_days: int = 30, before_days: int = 120):
    """Regulars who used to come and haven't been back for a while: the win-back audience."""
    now = timezone.now()
    return Customer.objects.filter(
        visits__gte=min_visits,
        last_visit_at__lt=now - timedelta(days=after_days),
        last_visit_at__gte=now - timedelta(days=before_days),
    )


def khata_add(customer: Customer, kind: str, amount_paise: int, *, by, order=None, method: str = "", note: str = ""):
    return KhataEntry.objects.create(customer=customer, kind=kind, amount_paise=amount_paise, order=order,
                                     method=method, note=note, recorded_by=by)


def khata_collect(customer: Customer, amount_paise: int, method: str, *, by, note: str = "") -> KhataEntry:
    if amount_paise <= 0:
        raise ValidationError({"amount_paise": "Enter an amount."})
    owed = customer.khata_balance_paise
    if owed <= 0:
        raise ValidationError({"detail": "Nothing is owed."})
    amount = min(amount_paise, owed)  # never collect more than is owed
    entry = khata_add(customer, KhataEntry.Kind.PAYMENT, -amount, by=by, method=method, note=note)
    record("customer.udhaar_collected", entity=customer,
           summary=f"₹{amount / 100:,.2f} collected from {customer.name or customer.phone} by {method}")
    return entry


def khata_status(customer: Customer) -> dict:
    """What a customer owes, since when (oldest unpaid bill, paid off oldest first) and against their limit."""
    entries = list(customer.khata_entries.order_by("created_at"))
    balance = sum(e.amount_paise for e in entries)
    paid = -sum(e.amount_paise for e in entries if e.amount_paise < 0)
    since = None
    for e in (e for e in entries if e.amount_paise > 0):
        if paid >= e.amount_paise:
            paid -= e.amount_paise
            continue
        since = e.created_at
        break
    limit = customer.credit_limit_paise
    return {
        "balance_paise": balance,
        "owed_since": since if balance > 0 else None,
        "days_owed": (timezone.now() - since).days if balance > 0 and since else 0,
        "credit_limit_paise": limit,
        "credit_left_paise": None if limit is None else max(0, limit - max(balance, 0)),
        "over_limit": limit is not None and balance > limit,
    }


def check_credit(customer: Customer, adding_paise: int, perms) -> None:
    """Udhaar beyond the customer's limit needs someone who may allow it."""
    limit = customer.credit_limit_paise
    if limit is None or adding_paise <= 0:
        return
    after = customer.khata_balance_paise + adding_paise
    if after > limit and "customers.credit.override" not in perms:
        raise ValidationError({"payments": f"This takes {customer.name or 'this customer'}'s udhaar to "
                                           f"₹{after / 100:,.0f}, over their ₹{limit / 100:,.0f} limit. "
                                           "Ask a manager, or take part of it now."})


def khata_write_off(customer: Customer, amount_paise: int, reason: str, *, by) -> KhataEntry:
    if not reason.strip():
        raise ValidationError({"reason": "Say why it is being written off."})
    owed = customer.khata_balance_paise
    if owed <= 0:
        raise ValidationError({"detail": "Nothing is owed."})
    if amount_paise <= 0 or amount_paise > owed:
        raise ValidationError({"amount_paise": f"Write off up to ₹{owed / 100:,.2f}."})
    entry = khata_add(customer, KhataEntry.Kind.WRITE_OFF, -amount_paise, by=by, note=reason[:200])
    record("customer.udhaar_written_off", entity=customer,
           summary=f"₹{amount_paise / 100:,.2f} of {customer.name or customer.phone}'s udhaar written off: {reason}")
    return entry
