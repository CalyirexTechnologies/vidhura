"""The end-of-day sales report by email (figures from the records, once per slot, retried, logged) and email campaigns
(consent, suppression, unsubscribe, approval, throttling, idempotent sending, honest results, tenant isolation).
Emails go to Django's in-memory outbox: nothing here sends a real email or WhatsApp message."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core import mail
from django.utils import timezone

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def gmail(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "cafe@example.com", "app-password"


@pytest.fixture
def no_smtp(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "", ""


def _report_settings(tenant, **kw):
    with tenant_context(tenant.id):
        from home.eod import settings_row

        s = settings_row()
        for k, v in {"email": "owner@example.com", "email_time": "21:30", "is_active": False, **kw}.items():
            setattr(s, k, v)
        s.save()
        return s


def _at(hh, mm, days=0):
    now = timezone.localtime()
    return (now + timedelta(days=days)).replace(hour=hh, minute=mm, second=0, microsecond=0)


# ---- the end-of-day report ------------------------------------------------------------------------------------------

def test_report_figures_come_from_the_records(shop, api, gmail):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa", 2)], payments=[{"method": "upi", "amount_paise": 22000}])
    bill(cashier, shop, [line(shop, "Filter coffee")], payments=[{"method": "cash", "amount_paise": 4000}])
    bill(cashier, shop, [line(shop, "Masala dosa")], customer_phone="98450 11111", customer_name="Ravi",
         payments=[{"method": "udhaar", "amount_paise": 11000}])
    r = owner.get("/api/home/eod-report/").json()
    with tenant_context(shop["tenant"].id):
        from django.db.models import Sum

        from customers.models import Customer
        from sales.models import Order, Payment

        paid = Order.objects.filter(status="paid")
        assert r["sales"]["sales_paise"] == paid.aggregate(s=Sum("total_paise"))["s"] == 37000
        assert r["sales"]["bills"] == paid.count() == 3
        received = Payment.objects.exclude(method="udhaar").aggregate(s=Sum("amount_paise"))["s"]
        assert r["payments"]["received_paise"] == received == 26000
        assert r["payments"]["on_credit_paise"] == 11000
        assert r["dues"]["owed_paise"] == 11000 and r["dues"]["customers"] == 1
        assert r["customers"]["new"] == Customer.objects.count() == 1
    assert {m["method"]: m["net_paise"] for m in r["payments"]["methods"]} == {"CASH": 4000, "UPI": 22000}
    assert r["items"]["rows"][0] == {"name": "Masala dosa", "qty": 3.0, "sales_paise": 33000}
    assert r["comparison"]["previous_sales_paise"] == 0 and r["comparison"]["change_pct"] is None
    assert r["adjustments"]["gst_paise"] > 0 and r["headline"] == "₹370 from 3 bills"
    html = owner.get("/api/home/eod-report/?html=1").json()
    assert "Payments received" in html["html"] and "₹370" in html["subject"]


def test_report_email_goes_once_per_slot_with_csv_and_a_late_scheduler_still_catches_it(shop, api, gmail):  # noqa: F811
    from home.digest import run_for_business

    _report_settings(shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from home.models import ReportDelivery

        assert run_for_business(_at(21, 20)) == []  # not yet
        done = run_for_business(_at(21, 32))
        assert any("report email" in d and "sent" in d for d in done)
        assert run_for_business(_at(21, 42)) == [] and run_for_business(_at(23, 0)) == []  # never twice
        d = ReportDelivery.objects.get()
        assert d.status == "sent" and d.slot == "21:30" and d.trigger == "schedule" and d.attempts == 1
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert msg.to == ["owner@example.com"] and "sales report" in msg.subject
    assert msg.attachments[0][0].startswith("sales-") and msg.attachments[0][2] == "text/csv"
    with tenant_context(shop["tenant"].id):
        assert run_for_business(_at(1, 0, days=1)) == []  # more than 3 hours late: skipped, not sent at 1 am
        assert any("sent" in d for d in run_for_business(_at(23, 59, days=1)) if "report email" in d)
        assert ReportDelivery.objects.count() == 2
    assert len(mail.outbox) == 2


def test_two_schedulers_at_once_still_send_one_report(shop, gmail):  # noqa: F811
    from home import eod

    _report_settings(shop["tenant"])
    with tenant_context(shop["tenant"].id):
        day = timezone.localdate()
        first = eod.claim("email", day, "21:30", "owner@example.com")
        assert first is not None and eod.claim("email", day, "21:30", "owner@example.com") is None


def test_a_failed_report_email_is_retried_then_marked_failed(shop, api, gmail, monkeypatch):  # noqa: F811
    from home import eod
    from messaging import email

    _report_settings(shop["tenant"])
    calls = {"n": 0}
    real = email.send

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] <= 1:
            raise email.EmailFailed("421 try again later")
        return real(*a, **kw)

    monkeypatch.setattr(email, "send", flaky)
    with tenant_context(shop["tenant"].id):
        from home.models import ReportDelivery

        eod.run_email(_at(21, 31))
        d = ReportDelivery.objects.get()
        assert d.status == "retry" and d.attempts == 1 and "421" in d.error and d.next_attempt_at
        assert eod.run_email(d.next_attempt_at - timedelta(seconds=5)) == []  # not before its time
        eod.run_email(d.next_attempt_at + timedelta(seconds=1))
        d.refresh_from_db()
        assert d.status == "sent" and d.attempts == 2 and d.error == ""

        monkeypatch.setattr(email, "send", lambda *a, **kw: (_ for _ in ()).throw(email.EmailFailed("535 bad login")))
        bad = eod.send_now("owner@example.com")
        for _ in range(5):
            if bad.status != "retry":
                break
            bad = eod.deliver(bad)
        assert bad.status == "failed" and bad.attempts == eod.MAX_ATTEMPTS and "535" in bad.error
    owner = api(shop["owner"], shop["tenant"])
    log = owner.get("/api/home/eod-report/deliveries/").json()
    assert {x["status"] for x in log} == {"sent", "failed"} and all(x["status_note"] for x in log)


def test_without_smtp_the_report_is_held_and_says_so(shop, api, no_smtp):  # noqa: F811
    _report_settings(shop["tenant"])
    owner = api(shop["owner"], shop["tenant"])
    r = owner.post("/api/home/eod-report/email/", {}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "held" and "SMTP_USER" in r.json()["status_note"]
    assert len(mail.outbox) == 0


def test_report_goes_only_to_the_owners_address_and_settings_are_owner_only(shop, api, gmail):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    assert "Settings" in owner.post("/api/home/eod-report/email/", {}, format="json").json()["to"]  # none set yet
    s = owner.put("/api/home/digest/settings/", {"is_active": True, "times": ["20:00"], "email": "Owner@Example.com",
                                                 "email_time": "22:15", "timezone": "Asia/Dubai",
                                                 "email_metrics": ["sales", "dues"]}, format="json").json()
    assert s["email"] == "owner@example.com" and s["email_time"] == "22:15" and s["timezone"] == "Asia/Dubai"
    assert s["email_metrics"] == ["sales", "dues"] and s["email_ready"] is True
    assert owner.put("/api/home/digest/settings/", {"is_active": True, "times": [], "timezone": "Mars/Base"},
                     format="json").status_code == 400
    assert cashier.put("/api/home/digest/settings/", {"is_active": True, "times": []}, format="json").status_code == 403
    assert owner.post("/api/home/eod-report/email/", {"to": "stranger@example.com"}, format="json").status_code == 400
    sent = owner.post("/api/home/eod-report/email/", {}, format="json").json()
    assert sent["status"] == "sent" and sent["to"] == "owner@example.com"
    body = mail.outbox[-1].body
    assert "PENDING AND OVERDUE PAYMENTS" in body and "PAYMENTS RECEIVED" not in body  # only the chosen sections


# ---- email campaigns ------------------------------------------------------------------------------------------------

def _customers(tenant):
    """Five customers: two who said yes with an email, one who never said yes, one without an email, one who said no."""
    with tenant_context(tenant.id):
        from customers.models import Customer

        long_ago = timezone.now() - timedelta(days=120)
        rows = [("Asha", "asha@example.com", True, long_ago), ("Bala", "bala@example.com", True, timezone.now()),
                ("Chitra", "chitra@example.com", None, long_ago), ("Dev", "", True, long_ago),
                ("Esha", "esha@example.com", False, long_ago)]
        out = {}
        for i, (name, email, yes, last) in enumerate(rows):
            out[name] = Customer.objects.create(phone=f"+9190000222{i}", name=name, email=email, marketing_opt_in=yes,
                                                visits=3, last_visit_at=last)
        return out


def _campaign(owner, audience="existing_customers", **extra):
    r = owner.post("/api/marketing/campaigns/", {"name": "Diwali", "channel": "email", "audience": audience,
                                                  "subject": "{name}, Diwali at our place",
                                                  "message": "Hi {name}, 15% off this week.", **extra}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def test_consent_and_suppression_decide_who_gets_a_campaign(shop, api, gmail):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _customers(shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from marketing.emailing import resolve, suppress

        r = resolve("existing_customers")
        assert (r["matched"], r["eligible"], r["no_email"], r["no_consent"]) == (5, 2, 1, 2)
        suppress("bala@example.com", "bounced")
        r = resolve("existing_customers")
        assert r["eligible"] == 1 and r["suppressed"] == 1
        lapsed = resolve("lapsed_days", {"days": 90})
        assert lapsed["eligible"] == 1 and lapsed["label"] == "No purchase in 90+ days"
    c = _campaign(owner)
    assert c["audience_size"] == 1 and c["status"] == "draft"
    audiences = owner.get("/api/marketing/contacts/").json()["audiences"]
    assert next(a for a in audiences if a["key"] == "existing_customers")["count"] == 1


def test_an_email_campaign_needs_approval_of_exactly_what_was_previewed(shop, api, gmail):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    _customers(shop["tenant"])
    c = _campaign(owner)
    assert len(mail.outbox) == 0  # creating sends nothing
    preview = owner.get(f"/api/marketing/campaigns/{c['id']}/preview/").json()
    assert preview["to_count"] == 2 and "Unsubscribe" in preview["html"] and "Chai Point" in preview["html"]
    edited = owner.patch(f"/api/marketing/campaigns/{c['id']}/", {"subject": "{name}, a Diwali treat"}, format="json")
    assert edited.status_code == 200
    stale = owner.post(f"/api/marketing/campaigns/{c['id']}/send/", {"fingerprint": preview["fingerprint"]},
                       format="json")
    assert stale.status_code == 409 and len(mail.outbox) == 0  # edited after the preview: not approved
    assert cashier.post(f"/api/marketing/campaigns/{c['id']}/send/", {}, format="json").status_code == 403
    fresh = owner.get(f"/api/marketing/campaigns/{c['id']}/preview/").json()["fingerprint"]
    sent = owner.post(f"/api/marketing/campaigns/{c['id']}/send/", {"fingerprint": fresh}, format="json").json()
    assert sent["status"] == "sending" and sent["approved_at"]
    again = owner.post(f"/api/marketing/campaigns/{c['id']}/send/", {"fingerprint": fresh}, format="json")
    assert again.status_code == 400
    assert owner.patch(f"/api/marketing/campaigns/{c['id']}/", {"message": "x"}, format="json").status_code == 400


def test_sending_is_throttled_idempotent_and_honest_and_unsubscribe_sticks(shop, api, client, gmail):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _customers(shop["tenant"])
    with tenant_context(shop["tenant"].id):
        from customers.models import Customer
        from marketing.emailing import email_settings

        Customer.objects.filter(name="Chitra").update(marketing_opt_in=True)  # three can get it now
        s = email_settings()
        s.daily_cap, s.gap_seconds = 2, 0
        s.save()
    c = _campaign(owner)
    assert c["audience_size"] == 3
    fp = owner.get(f"/api/marketing/campaigns/{c['id']}/preview/").json()["fingerprint"]
    owner.post(f"/api/marketing/campaigns/{c['id']}/send/", {"fingerprint": fp}, format="json")
    with tenant_context(shop["tenant"].id):
        from marketing.emailing import process_queue

        first = process_queue()
        assert first["sent"] == 2 and first["waiting"] == 1  # the daily limit
        assert process_queue() == {"sent": 0, "held": 0, "failed": 0, "skipped": 0, "waiting": 1}  # nothing twice
    assert len(mail.outbox) == 2
    msg = mail.outbox[0]
    assert msg.extra_headers["List-Unsubscribe"].startswith("<http") and "/u/" in msg.extra_headers["List-Unsubscribe"]
    assert "Chai Point" in msg.alternatives[0][0] and "said yes to offers" in msg.body
    detail = owner.get(f"/api/marketing/campaigns/{c['id']}/").json()
    stats = {m["key"]: m for m in detail["email_stats"]["metrics"]}
    assert detail["status"] == "sending" and stats["accepted"]["value"] == 2 and stats["attempted"]["value"] == 2
    assert stats["opens"]["tracked"] is False and stats["delivered"]["value"] is None

    # The button is counted once; the unsubscribe link stops them for good and counts on this campaign.
    click = msg.alternatives[0][0].split('href="')[1].split('"')[0].replace("&amp;", "&").split("/c/")[1]
    assert client.post(f"/api/public/click/{click}/", HTTP_X_APP_CSRF="1").json()["url"]
    client.post(f"/api/public/click/{click}/", HTTP_X_APP_CSRF="1")
    unsub = msg.extra_headers["List-Unsubscribe"].strip("<>").split("/u/")[1]
    assert client.post(f"/api/public/unsubscribe/{unsub}/", HTTP_X_APP_CSRF="1").json()["unsubscribed"] is True
    stats = owner.get(f"/api/marketing/campaigns/{c['id']}/").json()["email_stats"]
    assert stats["clicks"] == 1 and stats["unsubscribes"] == 1
    gone = msg.to[0]
    owner.post("/api/marketing/contacts/", {"email": gone, "opted_in": True}, format="json")  # staff can't re-add
    with tenant_context(shop["tenant"].id):
        from marketing.emailing import resolve
        from marketing.models import EmailSuppression

        assert EmailSuppression.objects.filter(email=gone, reason="unsubscribed").exists()
        assert resolve("existing_customers")["eligible"] == 2
        from marketing.models import CampaignRecipient

        CampaignRecipient.objects.filter(status="sent").update(sent_at=timezone.now() - timedelta(hours=25))
        from messaging.models import EmailMessage

        EmailMessage.objects.update(created_at=timezone.now() - timedelta(hours=25))
        process_queue()  # a day later the last one goes, and the campaign is done
    detail = owner.get(f"/api/marketing/campaigns/{c['id']}/").json()
    assert detail["status"] == "sent" and detail["sent_count"] == 3 and len(mail.outbox) == 3
    rows = owner.get(f"/api/marketing/campaigns/{c['id']}/recipients/").json()
    assert sorted(r["status"] for r in rows) == ["sent", "sent", "sent"]
    dash = owner.get("/api/marketing/email-dashboard/").json()
    assert dash["totals"]["accepted"] == 3 and dash["totals"]["clicks"] == 1
    assert next(m for m in dash["metrics"] if m["key"] == "opens")["tracked"] is False


def test_without_smtp_campaign_emails_are_held_not_sent(shop, api, no_smtp):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _customers(shop["tenant"])
    c = _campaign(owner)
    owner.post(f"/api/marketing/campaigns/{c['id']}/send/", {}, format="json")
    with tenant_context(shop["tenant"].id):
        from marketing.emailing import process_queue

        assert process_queue()["held"] == 2
    detail = owner.get(f"/api/marketing/campaigns/{c['id']}/").json()
    assert detail["status"] == "sent" and detail["sent_count"] == 0 and detail["email_stats"]["held"] == 2
    assert len(mail.outbox) == 0


def test_an_unsubscribe_after_queueing_is_honoured_before_sending(shop, api, gmail):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _customers(shop["tenant"])
    c = _campaign(owner)
    owner.post(f"/api/marketing/campaigns/{c['id']}/send/", {}, format="json")
    with tenant_context(shop["tenant"].id):
        from marketing.emailing import process_queue, unsubscribe
        from marketing.models import EmailContact

        unsubscribe(EmailContact.objects.get(email="asha@example.com"))
        out = process_queue()
        assert out["sent"] == 1 and out["skipped"] == 1
    assert [m.to for m in mail.outbox] == [["bala@example.com"]]


def test_campaigns_and_reports_stay_inside_their_business(shop, api, make_user, make_business, client, gmail):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _customers(shop["tenant"])
    c = _campaign(owner)
    _report_settings(shop["tenant"])
    owner.post("/api/home/eod-report/email/", {}, format="json")
    other_owner = make_user("Other")
    other = make_business(other_owner, "salon", "Glow Salon")
    them = api(other_owner, other)
    assert them.get(f"/api/marketing/campaigns/{c['id']}/").status_code == 404
    assert them.post(f"/api/marketing/campaigns/{c['id']}/send/", {}, format="json").status_code == 404
    assert them.get(f"/api/marketing/campaigns/{c['id']}/preview/").status_code == 404
    assert them.get("/api/home/eod-report/deliveries/").json() == []
    assert them.get("/api/marketing/email-dashboard/").json()["campaigns"] == []
    with tenant_context(other.id):
        from marketing.emailing import resolve

        assert resolve("existing_customers")["matched"] == 0


def test_ai_draft_picks_the_group_by_rules_and_flags_invented_prices(shop, api, monkeypatch):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _customers(shop["tenant"])
    calls = []

    class Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            block = SimpleNamespace(type="tool_use", id="t1", name="email_draft",
                                    input={"subject": "{name}, we miss you",
                                           "body": "Hi {name},\nMasala dosa is ₹110 and filter coffee just ₹15.\n"
                                                   "Come back for 15% off. Chai Point"})
            return SimpleNamespace(content=[block], stop_reason="tool_use",
                                   usage=SimpleNamespace(input_tokens=500, output_tokens=120))

    monkeypatch.setattr("ai.llm.client", lambda: SimpleNamespace(messages=Messages()))
    r = owner.post("/api/marketing/email-campaigns/draft/",
                   {"objective": "Send 15% off to customers who haven't purchased in 90 days"}, format="json")
    assert r.status_code == 200, r.json()
    d = r.json()
    assert d["audience"]["key"] == "lapsed_days" and d["audience"]["params"] == {"days": 90}
    assert d["audience"]["confident"] is True and d["audience"]["eligible"] == 1
    assert d["subject"] == "{name}, we miss you"
    assert any("₹15" in w for w in d["warnings"]) and not any("110" in w for w in d["warnings"])
    assert not any("15%" in w for w in d["warnings"])
    assert "Masala dosa" in calls[0]["messages"][0]["content"]  # the real menu went into the prompt
    vague = owner.post("/api/marketing/email-campaigns/draft/",
                       {"objective": "A promotional email for our coffee"}, format="json").json()
    assert vague["audience"]["confident"] is False  # the screen or Vidhura asks who should get it
    with tenant_context(shop["tenant"].id):
        from metering.models import CostEvent

        assert CostEvent.objects.filter(feature="ai.chat").count() == 2


@pytest.mark.django_db(transaction=True, databases=["default", "platform"])
def test_the_scheduler_command_runs_one_business_without_whatsapp(shop, gmail):  # noqa: F811
    from io import StringIO

    from django.core.management import call_command

    out = StringIO()
    _report_settings(shop["tenant"], email_time=timezone.localtime().strftime("%H:%M"))
    call_command("run_schedule", tenant=[str(shop["tenant"].id)], no_whatsapp=True, stdout=out)
    assert "Chai Point: report email for" in out.getvalue() and len(mail.outbox) == 1
    call_command("run_schedule", tenant=[str(shop["tenant"].id)], no_whatsapp=True, stdout=out)
    assert len(mail.outbox) == 1  # the second run finds the slot taken
