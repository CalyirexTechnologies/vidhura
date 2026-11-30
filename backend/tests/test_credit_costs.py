"""What AI costs, shown and audited: credits under each reply, the itemised usage log, credit use in the audit log
(with spikes flagged), and Vidhura staff's real-cost-against-credits page across businesses."""

import csv
import io
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.db import connection, connections
from django.utils import timezone

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401 - the scripted model fixture
from .test_sales import shop  # noqa: F401 - the shop fixture
from .test_voice import sarvam  # noqa: F401 - the Sarvam fixture

pytestmark = pytest.mark.django_db

WA = {"feature": "whatsapp.marketing", "provider": "wppconnect", "sku": "whatsapp.message", "module": "marketing"}


def use(tenant, who=None, n=1, *, at=None, feature="whatsapp.marketing"):
    """n messages (WhatsApp offers: 1 credit each), sent as `who` (a membership) or by Vidhura itself (None)."""
    from metering.services import record_cost

    user_id, member_id = (who.user_id, who.id) if who is not None else (None, None)
    with mock.patch("django.utils.timezone.now", return_value=at or timezone.now()):
        with tenant_context(tenant.id, user_id, member_id):
            return record_cost(**{**WA, "feature": feature}, quantities={"messages": n})


def member(tenant, user):
    from tenancy.models import Membership

    with tenant_context(tenant.id):
        return Membership.objects.get(user=user)


def test_one_credit_is_worth_the_smallest_packs_price_per_credit():
    from metering import credits

    assert credits.paise_per_credit() == Decimal("99.8")  # ₹499 for 500 credits, before GST
    assert credits.value_paise(2400) == 240 and credits.value_paise(-2400) == 240
    assert credits.spent(1560) == {"credits_used": "1.560", "credits_value_paise": 156}


def test_an_answer_says_what_it_used_and_is_one_line_in_the_audit_log(shop, api, model):  # noqa: F811
    from audit.models import AuditLog

    script, _ = model
    script += [reply([Block(type="tool_use", id="t1", name="sales_summary", input={})], "tool_use"),
               reply([Block(type="text", text="One bill so far.")], "end_turn")]
    r = api(shop["owner"], shop["tenant"]).post("/api/ai/ask/", {"message": "How is today?"}, format="json")
    assert r.status_code == 200, r.json()
    # Two model calls, each 1,200 tokens in (0.4 milli each) and 150 out (2 milli each): 2 x 780 milli-credits.
    assert r.json()["credits_used"] == "1.560" and r.json()["credits_value_paise"] == 156
    with tenant_context(shop["tenant"].id):
        lines = list(AuditLog.objects.filter(action="credits.used"))
        assert len(lines) == 1  # one answer, one line, however many model calls it took
        line = lines[0]
        assert line.summary == "AI answer: 1.56 credits (≈ ₹1.56)"
        assert line.actor_user_id == shop["owner"].id and line.membership_id == member(shop["tenant"], shop["owner"]).id
        assert line.after == {"feature": "ai.chat", "credits": 1.56, "value_paise": 156, "uses": 2}


def test_a_failed_answer_after_one_call_still_audits_what_it_used(shop, api, model):  # noqa: F811
    from audit.models import AuditLog

    script, _ = model
    script += [reply([Block(type="tool_use", id="t1", name="sales_summary", input={})], "tool_use")]  # then it fails
    r = api(shop["owner"], shop["tenant"]).post("/api/ai/ask/", {"message": "How is today?"}, format="json")
    assert r.status_code == 503  # the second call failed; the first was paid for
    with tenant_context(shop["tenant"].id):
        from metering.models import CreditEntry

        assert CreditEntry.objects.filter(kind="consume").count() == 1
        line = AuditLog.objects.get(action="credits.used")
        assert line.after["uses"] == 1 and line.summary == "AI answer: 0.78 credits (≈ ₹0.78)"


def test_reading_a_reply_aloud_sends_its_credits_in_headers(shop, api, sarvam):  # noqa: F811
    text = "Aaj 42 bill hue."
    r = api(shop["owner"], shop["tenant"]).post("/api/ai/voice/speak/", {"text": text, "language": "hi"}, format="json")
    assert r.status_code == 200 and r["Content-Type"] == "audio/mpeg"
    milli = len(text) * 8  # voice.tts: 8 milli-credits a character
    assert r["X-Credits-Used"] == f"{Decimal(milli) / 1000:.3f}"
    assert r["X-Credits-Value-Paise"] == str(round(milli * Decimal("99.8") / 1000))


def test_a_focus_voice_reply_reports_its_credits(shop, api):  # noqa: F811
    cashier = api(shop["cashier"], shop["tenant"])
    r = cashier.post("/api/ai/realtime/usage/", {"model": "gpt-realtime-2.1", "usage": {
        "input_token_details": {"audio_tokens": 400, "text_tokens": 900},
        "output_token_details": {"audio_tokens": 300}}}, format="json")
    assert r.status_code == 200
    milli = 400 * Decimal("2.8") + 900 * Decimal("0.35") + 300 * Decimal("5.5")  # 1120 + 315 + 1650
    assert r.json() == {"ok": True, "credits_used": f"{milli / 1000:.3f}",
                        "credits_value_paise": round(milli * Decimal("99.8") / 1000)}
    nothing = cashier.post("/api/ai/realtime/usage/", {"usage": {}}, format="json").json()
    assert nothing == {"ok": True, "credits_used": "0.000", "credits_value_paise": 0}


def test_the_usage_log_lists_every_credit_with_who_and_filters(shop, api):  # noqa: F811
    tenant = shop["tenant"]
    owner_m, cashier_m = member(tenant, shop["owner"]), member(tenant, shop["cashier"])
    last_month = timezone.localdate().replace(day=1) - timedelta(days=3)
    use(tenant, owner_m, 3)
    use(tenant, cashier_m, 2, feature="whatsapp.utility")  # receipts: 0.3 credits each
    use(tenant, None, 5)  # the offer drip, with nobody behind it
    use(tenant, owner_m, 7, at=timezone.make_aware(timezone.datetime.combine(last_month, timezone.datetime.min.time())))

    owner = api(shop["owner"], tenant)
    page = owner.get("/api/credits/usage/").json()
    rows = page["results"]
    # This month: the welcome credits and three uses (last month's use is outside the default range).
    assert page["count"] == 4 and [r["kind"] for r in rows] == ["consume", "consume", "consume", "grant"]
    drip, receipts, mine, welcome = rows
    assert drip["automatic"] and drip["who"] == "" and drip["credits"] == "-5.000" and drip["value_paise"] == 499
    assert receipts["who"] == "Cashier" and receipts["what"] == "WhatsApp receipt or reminder"
    assert receipts["credits"] == "-0.600" and receipts["value_paise"] == 60
    assert mine["who"] == "Owner" and mine["what"] == "WhatsApp offer" and mine["membership_id"] == str(owner_m.id)
    assert welcome["credits"] == "500.000" and welcome["what"] == "Credits given" and welcome["automatic"]
    assert page["totals"] == {"used": "8.600", "used_value_paise": 858, "added": "500.000"}
    assert {"key": str(cashier_m.id), "label": "Cashier"} in page["people"]
    assert page["paise_per_credit"] == "99.80"

    def ids(**q):
        return [r["what"] for r in owner.get("/api/credits/usage/", q).json()["results"]]

    assert ids(person=str(cashier_m.id)) == ["WhatsApp receipt or reminder"]
    assert ids(person="auto") == ["WhatsApp offer"]
    assert ids(feature="added") == ["Credits given"]
    assert ids(feature="whatsapp.utility") == ["WhatsApp receipt or reminder"]
    since = last_month.isoformat()
    assert len(ids(since=since)) == 5 and ids(since=since, until=since) == ["WhatsApp offer"]
    assert owner.get("/api/credits/usage/", {"person": "nobody"}).status_code == 400

    csv_r = owner.get("/api/credits/usage/export/", {"person": str(owner_m.id)})
    assert csv_r.status_code == 200 and csv_r["Content-Type"].startswith("text/csv")
    table = list(csv.reader(io.StringIO(csv_r.content.decode("utf-8-sig"))))
    assert table[0][:5] == ["Date", "Time", "Who", "What", "Credits"]
    assert len(table) == 2 and table[1][2:6] == ["Owner", "WhatsApp offer", "-3.000", "2.99"]

    cashier = api(shop["cashier"], tenant)  # a cashier can't see credits
    assert cashier.get("/api/credits/usage/").status_code == 403
    assert cashier.get("/api/credits/usage/export/").status_code == 403


def test_every_credit_use_is_in_the_audit_log_under_credits(shop, api):  # noqa: F811
    from audit.models import AuditLog

    tenant = shop["tenant"]
    use(tenant, member(tenant, shop["cashier"]), 2)
    use(tenant, None, 4)  # an automatic job: no person, and that's fine
    with tenant_context(tenant.id):
        automatic = AuditLog.objects.get(action="credits.used", membership_id=None)
        assert automatic.actor_user_id is None and automatic.actor_label == "system"
        assert automatic.summary == "WhatsApp offer: 4 credits (≈ ₹3.99)"

    owner = api(shop["owner"], tenant)
    assert {"key": "credits", "label": "Credits"} in owner.get("/api/audit/filters/").json()["modules"]
    credit_rows = owner.get("/api/audit/", {"module": "credits"}).json()["results"]
    assert sorted(r["summary"] for r in credit_rows) == ["WhatsApp offer: 2 credits (≈ ₹2.00)",
                                                          "WhatsApp offer: 4 credits (≈ ₹3.99)"]
    assert all(r["module"] == "credits" for r in credit_rows)
    assert not any(r["action"].startswith("credits.") for r in owner.get("/api/audit/", {"module": "expenses"}).json()["results"])

    days = owner.get("/api/audit/credits/").json()
    today = timezone.localdate().isoformat()
    assert {(d["day"], d["person"], d["credits"], d["automatic"]) for d in days} == {
        (today, "Cashier", "2.000", False), (today, "Vidhura (automatic)", "4.000", True)}
    assert owner.get("/api/audit/summary/").json()["credits_today"][0]["person"] == "Vidhura (automatic)"
    assert api(shop["cashier"], tenant).get("/api/audit/credits/").status_code == 403


def test_a_spike_in_someones_credit_use_is_worth_a_look(shop, api):  # noqa: F811
    from audit import insights
    from metering.models import CreditAccount

    tenant = shop["tenant"]
    cashier_m = member(tenant, shop["cashier"])
    now = timezone.now()
    for d in (2, 5, 9):
        use(tenant, cashier_m, 10, at=now - timedelta(days=d))  # about 1 credit a day over the month
    use(tenant, cashier_m, 25)  # today
    use(tenant, member(tenant, shop["owner"]), 5)  # small: never worth a look

    with tenant_context(tenant.id):
        spikes = insights.credit_spikes()
    assert [(s["kind"], s["person"], s["today"]) for s in spikes] == [("credits_spike", "Cashier", 25.0)]
    assert spikes[0]["usual_per_day"] == 1.0 and spikes[0]["module"] == "credits"
    assert spikes[0]["text"] == "Cashier: 25.0 credits used today (usually about 1 a day)"

    with tenant_context(tenant.id):  # a month's allowance of 100 credits: 30 in one day is a big share
        CreditAccount.objects.update(monthly_allowance_milli=100_000)
    unusual = api(shop["owner"], tenant).get("/api/audit/summary/").json()["unusual_today"]
    share = next(u for u in unusual if u["kind"] == "credits_share")
    assert share["share_pct"] == 30 and share["basis"] == "allowance"
    assert share["text"] == "30.0 credits used today: 30% of this month's allowance"
    assert any(u["kind"] == "credits_spike" and u["membership_id"] == str(cashier_m.id) for u in unusual)


def test_platform_costs_are_for_vidhura_staff_only(shop, api):  # noqa: F811
    r = api(shop["owner"], shop["tenant"]).get("/api/platform/costs/")
    assert r.status_code == 403
    assert api().get("/api/platform/costs/").status_code in (401, 403)


@pytest.mark.django_db(transaction=True, databases=["default", "platform"])
def test_staff_see_real_cost_against_credits_for_every_business(make_user, make_business, api):
    from metering.models import CostEvent, CreditEntry
    from metering.services import record_cost

    # A new test database: give the read-only platform role the SELECT it has on the real one (infra/db-init). Only
    # when it's missing, so runs sharing the test database don't rewrite the same catalog rows at once.
    role = connection.ops.quote_name(connections["platform"].settings_dict["USER"])
    with connection.cursor() as cur:
        cur.execute("SELECT bool_and(has_table_privilege(%s, c.oid, 'SELECT')) FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'",
                    [connections["platform"].settings_dict["USER"]])
        if not cur.fetchone()[0]:
            cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role}")
    a_owner, b_owner = make_user("Asha"), make_user("Bala")
    a, b = make_business(a_owner, "cafe", "Asha Cafe"), make_business(b_owner, "salon", "Bala Salon")
    chat = {"feature": "ai.chat", "provider": "bedrock", "sku": "us.anthropic.claude-sonnet-5-5", "module": "ai"}
    with tenant_context(a.id, a_owner.id):
        record_cost(**chat, quantities={"input_tokens": 3000, "output_tokens": 500})
        record_cost(**chat, quantities={"input_tokens": 3000, "output_tokens": 500}, simulated=True)  # a dry run
        record_cost(feature="whatsapp.utility", provider="msg91", sku="whatsapp.utility", quantities={"messages": 4})
    with tenant_context(b.id, b_owner.id):
        record_cost(feature="voice.tts", provider="sarvam", sku="bulbul:v3", quantities={"characters": 600})
    record_cost(feature="google.places", provider="google", sku="places.autocomplete", quantities={"requests": 10})

    staff = make_user("Vidhura staff")
    staff.is_platform_staff = True
    staff.save(update_fields=["is_platform_staff"])
    r = api(staff).get("/api/platform/costs/")
    assert r.status_code == 200, r.content
    out = r.json()
    assert out["month"] == timezone.localdate().strftime("%Y-%m") and out["paise_per_credit"] == "99.80"

    from metering import credits

    def expected(tenant):
        with tenant_context(tenant.id):
            cost = sum(e.cost_inr_paise for e in CostEvent.objects.filter(tenant_id=tenant.id, simulated=False))
            milli = -sum(e.amount_milli for e in CreditEntry.objects.filter(kind="consume", simulated=False))
        return cost, milli

    rows = {row["name"]: row for row in out["businesses"]}
    for tenant in (a, b):
        cost, milli = expected(tenant)
        row = rows[tenant.name]
        assert cost > 0 and row["cost_paise"] == cost
        assert Decimal(row["credits"]) == credits.to_credits(milli)
        assert row["credits_value_paise"] == credits.value_paise(milli)
        assert row["margin_paise"] == credits.value_paise(milli) - cost
    asha = rows["Asha Cafe"]
    assert {p["provider"] for p in asha["by_provider"]} == {"bedrock", "msg91"}
    chat_row = next(f for f in asha["by_feature"] if f["feature"] == "ai.chat")
    assert chat_row["events"] == 1 and chat_row["credits"] == "2.200"  # the dry run is left out of both sides
    assert out["simulated_events"] == 1
    assert out["platform"]["cost_paise"] > 0 and out["platform"]["by_feature"][0]["feature"] == "google.places"
    total_cost = asha["cost_paise"] + rows["Bala Salon"]["cost_paise"] + out["platform"]["cost_paise"]
    assert out["totals"]["cost_paise"] == total_cost
    assert out["totals"]["margin_paise"] == out["totals"]["credits_value_paise"] - total_cost

    last = api(staff).get("/api/platform/costs/", {"month": "2020-01"}).json()
    assert last["businesses"] == [] and last["totals"]["cost_paise"] == 0
    assert api(staff).get("/api/platform/costs/", {"month": "soon"}).status_code == 400


def test_staff_get_the_cost_page_in_their_menu_and_nobody_else(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    hrefs = lambda client: [i["href"] for g in client.get("/api/session/").json()["nav"] for i in g["items"]]  # noqa: E731
    assert "/app/platform/costs" not in hrefs(owner)
    shop["owner"].is_platform_staff = True
    shop["owner"].save(update_fields=["is_platform_staff"])
    assert "/app/platform/costs" in hrefs(api(shop["owner"], shop["tenant"]))
