"""Send one test email through the configured account, to check SMTP after adding the credentials.

    python manage.py send_test_email --to you@example.com
    python manage.py send_test_email --to you@example.com --tenant <business id>   # also logged in that business

Says plainly what happened: not set up (which settings are missing, never their values), refused (the server's
reason), or accepted by the mail server. Delivery itself isn't reported over SMTP: look in the inbox (and spam).
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send one test email through SMTP (Gmail app password) to the address you give."

    def add_arguments(self, parser):
        parser.add_argument("--to", required=True, help="Where to send the test")
        parser.add_argument("--tenant", default="", help="A business id: log and meter it there")

    def handle(self, *args, **opts):
        from messaging import email

        to = opts["to"].strip()
        if "@" not in to:
            raise CommandError("--to must be an email address.")
        missing = [name for name, value in (("SMTP_USER", settings.EMAIL_HOST_USER),
                                            ("SMTP_PASSWORD", settings.EMAIL_HOST_PASSWORD)) if not value]
        if missing:
            raise CommandError(f"Email isn't set up: {', '.join(missing)} missing in backend/.env. Nothing was sent.")
        subject = "Vidhura test email"
        text = ("This is a test from Vidhura. If you can read this, email is set up: bills, offer emails and the "
                "end-of-day report can be sent.")
        html = email.layout("Vidhura", "Email works", f"<p>{text}</p>")
        if opts["tenant"]:
            from core.context import tenant_context

            with tenant_context(opts["tenant"]):
                try:
                    how = email.send(to, subject, text, html, feature="email.transactional", module="core")
                except email.EmailFailed as exc:
                    raise CommandError(f"The mail server refused it: {exc}") from None
        else:
            from django.core.mail import EmailMultiAlternatives

            from metering.services import record_cost

            msg = EmailMultiAlternatives(subject=subject, body=text, to=[to],
                                         from_email=f"Vidhura <{email.from_address()}>")
            msg.attach_alternative(html, "text/html")
            try:
                msg.send(fail_silently=False)
            except Exception as exc:  # noqa: BLE001 - SMTP raises many kinds
                raise CommandError(f"The mail server refused it: {exc}") from None
            record_cost(feature="email.transactional", module="core", provider="gmail", sku="email.message",
                        quantities={"messages": 1})
            how = "email"
        self.stdout.write(f"Accepted by the mail server ({settings.EMAIL_HOST}) for {to}." if how == "email"
                          else "Kept as a preview (email isn't set up).")
        self.stdout.write("SMTP doesn't report delivery: check the inbox, and the spam folder, of that address.")
