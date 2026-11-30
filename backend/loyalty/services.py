"""Earning and redeeming points, and what the loyalty programme is doing for the business."""

from datetime import timedelta
from decimal import ROUND_FLOOR, Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record

from .models import Entry, Program


def program() -> Program:
    return Program.objects.first() or Program.objects.create()


def balance(customer) -> int:
    return customer.loyalty_entries.aggregate(p=Sum("points"))["p"] or 0


def redeem_value(customer, points: int, gross_after_discount: int) -> int:
    """Check a redemption and return what it takes off the bill, in paise."""
    if points <= 0:
        return 0
    p = program()
    if not p.is_active:
        raise ValidationError({"redeem_points": "Loyalty points are switched off."})
    if customer is None:
        raise ValidationError({"redeem_points": "Add the customer's phone number to use their points."})
    have = balance(customer)
    if points > have:
        raise ValidationError({"redeem_points": f"{customer.name or 'This customer'} has {have} points."})
    if points < p.min_redeem_points:
        raise ValidationError({"redeem_points": f"Use at least {p.min_redeem_points} points at a time."})
    value = points * p.point_value_paise
    cap = gross_after_discount * p.max_redeem_pct // 100
    if value > cap:
        raise ValidationError({"redeem_points": f"Points can pay up to {p.max_redeem_pct}% of a bill "
                                                f"(₹{cap / 100:,.0f} here, {cap // p.point_value_paise} points)."})
    return value


def after_payment(order, redeemed_points: int, membership) -> int:
    """Record points used and points earned on a paid bill. Returns the points earned."""
    p = program()
    customer = order.customer
    if not p.is_active or customer is None:
        return 0
    if redeemed_points:
        Entry.objects.create(customer=customer, kind=Entry.Kind.REDEEM, points=-redeemed_points, order=order,
                             created_by=membership, note=f"Bill {order.bill_number}")
    earned = int((Decimal(order.taxable_paise) / 10000 * p.points_per_100).to_integral_value(ROUND_FLOOR))
    if earned > 0:
        Entry.objects.create(customer=customer, kind=Entry.Kind.EARN, points=earned, order=order,
                             created_by=membership, note=f"Bill {order.bill_number}")
    if p.welcome_points and not customer.loyalty_entries.filter(kind=Entry.Kind.WELCOME).exists():
        Entry.objects.create(customer=customer, kind=Entry.Kind.WELCOME, points=p.welcome_points, order=order,
                             note="Welcome points")
    if p.birthday_points and customer.birthday_day and customer.birthday_month:
        today = timezone.localdate()
        try:
            bday = today.replace(month=customer.birthday_month, day=customer.birthday_day)
        except ValueError:
            bday = None
        given = customer.loyalty_entries.filter(kind=Entry.Kind.BIRTHDAY, created_at__year=today.year).exists()
        if bday and abs((bday - today).days) <= 3 and not given:
            Entry.objects.create(customer=customer, kind=Entry.Kind.BIRTHDAY, points=p.birthday_points, order=order,
                                 note="Birthday points")
    return earned


def reverse_order(order, membership) -> None:
    """A cancelled bill takes back the points it earned and gives back the points it used."""
    net = Entry.objects.filter(order=order).exclude(kind=Entry.Kind.REVERSAL).aggregate(p=Sum("points"))["p"] or 0
    done = Entry.objects.filter(order=order, kind=Entry.Kind.REVERSAL).exists()
    if net and not done and order.customer_id:
        Entry.objects.create(customer_id=order.customer_id, kind=Entry.Kind.REVERSAL, points=-net, order=order,
                             created_by=membership, note=f"Bill {order.bill_number or ''} cancelled")


def adjust(customer, points: int, note: str, membership) -> Entry:
    if not points or not note.strip():
        raise ValidationError({"detail": "Give the number of points and a reason."})
    if balance(customer) + points < 0:
        raise ValidationError({"points": "That would take the balance below zero."})
    entry = Entry.objects.create(customer=customer, kind=Entry.Kind.ADJUST, points=points, note=note[:200],
                                 created_by=membership)
    record("loyalty.adjusted", entity=customer, summary=f"{points:+d} points for {customer.name or customer.phone}: {note}")
    return entry


def overview(days: int = 30) -> dict:
    """Members, points out there (and what they're worth), earned and used recently, and the top members."""
    from customers.models import Customer
    from sales.models import Order

    p = program()
    since = timezone.now() - timedelta(days=days)
    by_customer = Entry.objects.values("customer_id").annotate(points=Sum("points")).filter(points__gt=0)
    outstanding = sum(r["points"] for r in by_customer)
    recent = Entry.objects.filter(created_at__gte=since).aggregate(
        earned=Sum("points", filter=Q(kind__in=["earn", "welcome", "birthday"])),
        used=Sum("points", filter=Q(kind="redeem")), redemptions=Count("id", filter=Q(kind="redeem")))
    members = Entry.objects.values("customer_id").distinct().count()
    top_ids = [r["customer_id"] for r in sorted(by_customer, key=lambda r: -r["points"])[:5]]
    names = {c.id: c for c in Customer.objects.filter(id__in=top_ids)}
    member_orders = Order.objects.filter(status="paid", paid_at__gte=since, customer_id__in=Entry.objects.values(
        "customer_id"))
    all_orders = Order.objects.filter(status="paid", paid_at__gte=since)
    member_sales = member_orders.aggregate(s=Sum("total_paise"), n=Count("id"))
    all_sales = all_orders.aggregate(s=Sum("total_paise"), n=Count("id"))
    return {
        "active": p.is_active, "points_per_100": float(p.points_per_100), "point_value_paise": p.point_value_paise,
        "members": members, "points_outstanding": outstanding,
        "liability_paise": outstanding * p.point_value_paise,
        "earned_points": recent["earned"] or 0, "used_points": -(recent["used"] or 0),
        "redemptions": recent["redemptions"] or 0, "days": days,
        "member_share_of_sales_pct": round((member_sales["s"] or 0) * 100 / all_sales["s"], 1) if all_sales["s"] else None,
        "member_average_bill_paise": round((member_sales["s"] or 0) / member_sales["n"]) if member_sales["n"] else None,
        "average_bill_paise": round((all_sales["s"] or 0) / all_sales["n"]) if all_sales["n"] else None,
        "top_members": [{"customer_id": str(cid), "name": names[cid].name if cid in names else "",
                         "points": next(r["points"] for r in by_customer if r["customer_id"] == cid)} for cid in top_ids],
    }


def refund_points(order, refund_paise: int, membership) -> int:
    """Take back the points earned on the refunded part of a bill (never below zero)."""
    if not order.customer_id or not order.total_paise or refund_paise <= 0:
        return 0
    earned = Entry.objects.filter(order=order, kind=Entry.Kind.EARN).aggregate(p=Sum("points"))["p"] or 0
    take = min(int(earned * refund_paise / order.total_paise), max(0, balance(order.customer)))
    if take > 0:
        Entry.objects.create(customer_id=order.customer_id, kind=Entry.Kind.REVERSAL, points=-take, order=order,
                             created_by=membership, note=f"Refund on bill {order.bill_number}")
    return take
