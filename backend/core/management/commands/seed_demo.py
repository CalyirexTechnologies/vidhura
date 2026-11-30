"""Demo data for local development: two FICTIONAL businesses on one platform.

All names, phone numbers and GSTINs are made up. Nothing is ever sent in dev (OTP codes are echoed).
    python manage.py seed_demo
"""

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction

from access.models import Role
from accounts.models import User
from core.context import tenant_context
from core.validators import gstin_check_char
from metering.services import record_cost
from tenancy.models import Device, Location, Membership, MembershipLocation
from tenancy.services import create_business, create_location, hash_device_token, new_device_token


def fake_gstin(state: str, pan: str) -> str:
    body = f"{state}{pan}1Z"
    return body + gstin_check_char(body)


PEOPLE = {
    "nisha": ("+919000010001", "Nisha Kamath"),
    "ravi": ("+919000010002", "Ravi Kumar"),
    "deepa": ("+919000010003", "Deepa N"),
    "meera": ("+919000020001", "Meera Iyer"),
    "anjali": ("+919000020002", "Anjali S"),
    "farah": ("+919000020003", "Farah K"),
    "kiran": ("+919000030001", "Kiran Shetty"),
}


class Command(BaseCommand):
    help = "Create two demo businesses (a café and a salon) with staff in different roles."

    @transaction.atomic
    def handle(self, *args, **options):
        if User.objects.filter(phone=PEOPLE["nisha"][0]).exists():
            self.stdout.write(self.style.WARNING("Demo data already exists. Nothing to do."))
            return
        users = {k: User.objects.create_user(p, name=n) for k, (p, n) in PEOPLE.items()}

        cafe = create_business(owner=users["nisha"], name="Morning Mist Café", template_key="cafe", location={
            "name": "Indiranagar", "latitude": "12.978400", "longitude": "77.640800", "city": "Bengaluru", "state_code": "29", "pincode": "560038",
            "address_line1": "12th Main, HAL 2nd Stage", "gstin": fake_gstin("29", "AAAAA0000A")})
        salon = create_business(owner=users["meera"], name="Lotus Glow Salon & Spa", template_key="salon", location={
            "name": "Jayanagar", "latitude": "12.925000", "longitude": "77.593800", "city": "Bengaluru", "state_code": "29", "pincode": "560041",
            "address_line1": "4th Block", "gstin": fake_gstin("29", "BBBBB1111B")})

        with tenant_context(cafe.id, users["nisha"].id):
            indiranagar = Location.objects.get(name="Indiranagar")
            koramangala = create_location(name="Koramangala", latitude="12.935200", longitude="77.624500", city="Bengaluru",
                                          state_code="29", pincode="560034")
            self._member(users["ravi"], "location_manager", [koramangala], title="Outlet manager")
            self._member(users["deepa"], "cashier", [indiranagar], pin="1234")
            self._member(users["kiran"], "accountant", None)
            token = new_device_token(cafe.id)
            Device.objects.create(name="Counter 1", location=indiranagar, token_hash=hash_device_token(token))
            for tokens_in, tokens_out in [(3200, 450), (2800, 600), (4100, 520)]:
                record_cost(feature="ai.chat", module="ai", provider="bedrock", sku="us.anthropic.claude-sonnet-5-5",
                            quantities={"input_tokens": tokens_in, "output_tokens": tokens_out}, simulated=True)

        with tenant_context(salon.id, users["meera"].id):
            jayanagar = Location.objects.get(name="Jayanagar")
            self._member(users["anjali"], "service_staff", [jayanagar], title="Senior Stylist", pin="2468")
            self._member(users["farah"], "front_desk", [jayanagar])
            self._member(users["kiran"], "accountant", None)
            record_cost(feature="voice.tts", module="ai", provider="sarvam", sku="bulbul",
                        quantities={"seconds": 42}, simulated=True)

        self.stdout.write(self.style.SUCCESS("Demo data created. Sign in with any phone below; the OTP is shown on screen."))
        rows = [
            ("Nisha Kamath", PEOPLE["nisha"][0], "Owner, Morning Mist Café"),
            ("Ravi Kumar", PEOPLE["ravi"][0], "Manager, Koramangala only"),
            ("Deepa N", PEOPLE["deepa"][0], "Cashier, Indiranagar (counter PIN 1234)"),
            ("Meera Iyer", PEOPLE["meera"][0], "Owner, Lotus Glow Salon & Spa"),
            ("Anjali S", PEOPLE["anjali"][0], "Stylist / Therapist (counter PIN 2468)"),
            ("Farah K", PEOPLE["farah"][0], "Front Desk, Lotus Glow"),
            ("Kiran Shetty", PEOPLE["kiran"][0], "Accountant at BOTH businesses (business switcher)"),
        ]
        for name, phone, what in rows:
            self.stdout.write(f"  {name:<14} {phone}  {what}")
        self.stdout.write(f"\n  Café counter device token (shown once): {token}")

    @staticmethod
    def _member(user, role_key, locations, title="", pin=None):
        m = Membership.objects.create(user=user, role=Role.objects.get(key=role_key), title=title,
                                      all_locations=locations is None, pin_hash=make_password(pin) if pin else "")
        for loc in locations or []:
            MembershipLocation.objects.create(membership=m, location=loc)
        return m
