import itertools

import pytest
from rest_framework.test import APIClient

from accounts.models import User
from core.context import tenant_context

_phones = itertools.count(1)


@pytest.fixture(autouse=True)
def _fast_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def _no_live_services(settings):
    """Tests never send real WhatsApp messages from the linked number, or speak through OpenAI."""
    settings.WHATSAPP = {**settings.WHATSAPP, "PROVIDER": "off", "ALLOW_ONLY": set()}
    settings.VOICE = {**settings.VOICE, "TTS_PROVIDER": "sarvam"}
    settings.AI = {**settings.AI, "OPENAI_BACKUP": False}  # tests that want the AI backup turn it on, mocked
    # Nothing from backend/.env reaches MSG91 either: every live value back to its code default (tests that need
    # one set it themselves, with the provider mocked).
    settings.MESSAGING = {**settings.MESSAGING, "MODE": "dev", "MSG91_AUTH_KEY": "", "MSG91_WA_NUMBER": "",
                          "MSG91_WA_DIGEST_TEMPLATE": "", "MSG91_WA_DIGEST_PARAMS": "1", "MSG91_SMS_OTP_TEMPLATE_ID": "",
                          "MSG91_SMS_OTP_VAR": "otp", "MSG91_SMS_SENDER": "", "MSG91_SMS_OTP_TEXT": ""}
    settings.OTP = {**settings.OTP, "SMS_NUMBERS": set(), "WHATSAPP_NUMBERS": set()}
    settings.LOGIN = {"ALLOW_ONLY": set()}  # tests that limit sign-in set their own list
    # Nor the real Gmail account: email looks "not set up" unless a test sets it, and the mail goes to Django's
    # in-memory outbox, never to SMTP.
    settings.EMAIL_HOST_USER = settings.EMAIL_HOST_PASSWORD = settings.EMAIL_FROM = ""
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    # Nor a headless browser for the bill's picture: the PDF goes (tests that want the picture mock it).
    settings.BILL_IMAGE_BROWSER = "off"


@pytest.fixture(autouse=True)
def _clear_cache():
    from django.core.cache import cache

    cache.clear()


def new_phone() -> str:
    return f"+9198{next(_phones):08d}"


@pytest.fixture
def make_user(db):
    def make(name: str = "Test Person") -> User:
        return User.objects.create_user(new_phone(), name=name)

    return make


@pytest.fixture
def make_business(db):
    from tenancy.services import create_business

    def make(owner: User, template: str = "cafe", name: str | None = None, city: str = "Bengaluru"):
        return create_business(
            owner=owner,
            name=name or f"{template.title()} {owner.name}",
            template_key=template,
            location={"name": "Main", "city": city, "state_code": "29"},
        )

    return make


@pytest.fixture
def add_location(db):
    from tenancy.services import create_location

    def add(tenant, name: str):
        with tenant_context(tenant.id):
            return create_location(name=name, city="Bengaluru", state_code="29")

    return add


@pytest.fixture
def add_member(db):
    from access.models import Role
    from tenancy.models import Membership, MembershipLocation

    def add(tenant, user, role_key: str, locations=None):
        with tenant_context(tenant.id):
            role = Role.objects.get(key=role_key)
            m = Membership.objects.create(user=user, role=role, all_locations=locations is None)
            for loc in locations or []:
                MembershipLocation.objects.create(membership=m, location=loc)
            return m

    return add


@pytest.fixture
def api():
    """api(user, tenant) -> an APIClient signed in as user, working inside tenant."""

    def make(user=None, tenant=None) -> APIClient:
        client = APIClient()
        client.defaults["HTTP_X_APP_CSRF"] = "1"
        if tenant is not None:
            client.defaults["HTTP_X_TENANT_ID"] = str(tenant.id)
        if user is not None:
            client.force_authenticate(user=user)
        return client

    return make


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    """The read-only platform role (seed and demo commands find businesses through it) gets the test database's tables,
    as infra/db-init/02-platform-role.sql grants it the real database's."""
    from django.conf import settings
    from django.db import connection

    role = settings.DATABASES.get("platform", {}).get("USER")
    if role and role != settings.DATABASES["default"].get("USER"):
        with django_db_blocker.unblock(), connection.cursor() as c:
            c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
            if c.fetchone():
                c.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role}"')
