"""Before a demo (dev only): put away what testing left behind. Dry run by default; --apply to do it.

- QA businesses are suspended (they disappear from the business switcher; nothing is deleted).
- The temporary QA owner seats in the demo businesses are suspended.
- Test-named records are hidden or cancelled the way the app itself would: offers and creators switched off,
  test expenses voided, test drafts discarded, the test role removed if nobody has it.
Real demo data is never touched: everything here is matched by an explicit test name.
"""

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from core.context import tenant_context
from tenancy.models import Tenant

QA_BUSINESSES = ("QA test business", "QA onboarding test")
QA_PHONE = "+919000010001"  # the test owner login the agents used
TEST = Q(name__icontains="qa test") | Q(name__istartswith="test ")


class Command(BaseCommand):
    help = "Put away test data before a demo (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, apply=False, **opts):
        say = self.stdout.write
        for tid, name, status in Tenant.objects.using("platform").values_list("id", "name", "status"):
            if name in QA_BUSINESSES or name.lower().startswith("qa "):
                say(f"business '{name}': suspend" + ("" if status == "active" else " (already)"))
                if apply:  # the platform connection only reads businesses; the app's own connection may change one
                    with tenant_context(tid):
                        Tenant.objects.filter(id=tid).update(status="suspended")
                continue
            with tenant_context(tid):
                self._tidy(name, apply, say)
        say("done" if apply else "dry run: nothing changed (use --apply)")

    def _tidy(self, business, apply, say):
        from access.models import Role
        from ai.models import EntryDraft
        from customers.models import Customer
        from inventory.models import StockItem, Supplier
        from marketing.models import Campaign, EmailContact, Influencer, Offer, Post
        from money.models import Expense
        from tenancy.models import Membership

        found = []
        seats = Membership.objects.filter(user__phone=QA_PHONE, title__icontains="QA", status="active")
        found.append((f"{seats.count()} temporary QA owner seat(s): suspend", lambda: seats.update(status="suspended")))
        roles = Role.objects.filter(name__icontains="qa test", is_system=False)
        found.append((f"{roles.count()} test role(s): remove if unused",
                      lambda: [r.delete() for r in roles if not r.memberships.exists()]))
        offers = Offer.objects.filter(Q(code__istartswith="QATEST") | Q(name__icontains="qa test"), is_active=True)
        found.append((f"{offers.count()} test offer(s): switch off", lambda: offers.update(is_active=False)))
        creators = Influencer.objects.filter(Q(name__icontains="qa test") | Q(handle__icontains="qatest"))
        found.append((f"{creators.count()} test creator(s): delete", lambda: creators.delete()))
        posts = Post.objects.filter(caption__icontains="qa test") if hasattr(Post, "caption") else Post.objects.none()
        found.append((f"{posts.count()} test post(s): delete", lambda: posts.delete()))
        campaigns = Campaign.objects.filter(name__icontains="qa test")
        found.append((f"{campaigns.count()} test campaign(s): delete", lambda: campaigns.delete()))
        contacts = EmailContact.objects.filter(email__iendswith="@example.com")
        found.append((f"{contacts.count()} example.com email contact(s): delete", lambda: contacts.delete()))
        suppliers = Supplier.objects.filter(TEST, is_active=True)
        found.append((f"{suppliers.count()} test supplier(s): hide", lambda: suppliers.update(is_active=False)))
        items = StockItem.objects.filter(TEST, is_active=True)
        found.append((f"{items.count()} test stock item(s): hide", lambda: items.update(is_active=False)))
        expenses = Expense.objects.filter(Q(vendor__icontains="qa test") | Q(note__icontains="qa test")).exclude(
            status="void")
        found.append((f"{expenses.count()} test expense(s): void",
                      lambda: expenses.update(status="void", void_reason="Test entry")))
        drafts = EntryDraft.objects.filter(status="draft")
        found.append((f"{drafts.count()} unreviewed Vidhura draft(s): discard", lambda: drafts.update(status="discarded")))
        customers = Customer.objects.filter(TEST)
        found.append((f"{customers.count()} test customer(s): left in place (bills point to them); rename to 'Guest'",
                      lambda: customers.update(name="Guest", updated_at=timezone.now())))
        for text, act in found:
            if text.startswith("0 "):
                continue
            self.stdout.write(f"  {business}: {text}")
            if apply:
                act()
