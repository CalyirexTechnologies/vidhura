"""Dev only: print sign-in cookies for a phone number, so browser tests don't burn sign-in codes.

    python manage.py dev_session 9000010001
Set them in the browser for 127.0.0.1: eq_access (path /) and eq_refresh (path /api/auth/), both httpOnly.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from accounts.tokens import issue_user_tokens


class Command(BaseCommand):
    help = "Print dev sign-in cookies for a phone number (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument("phone")

    def handle(self, *args, phone, **opts):
        if not settings.DEBUG:
            raise CommandError("Only in development.")
        digits = "".join(ch for ch in phone if ch.isdigit())[-10:]
        user = User.objects.filter(phone=f"+91{digits}").first()
        if user is None:
            raise CommandError("No such user.")
        access, refresh = issue_user_tokens(user)
        self.stdout.write(f"eq_access={access}\neq_refresh={refresh}")
