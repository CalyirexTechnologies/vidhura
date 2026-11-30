"""Audit log, credits and cost events: append-only records; clients see credits, never costs."""

import pytest
from django.db import transaction

from core.context import tenant_context
from core.validators import gstin_check_char, validate_gstin

pytestmark = pytest.mark.django_db


def test_audit_log_is_append_only(make_user, make_business, api):
    from audit.models import AuditLog

    owner = make_user("Owner")
    tenant = make_business(owner, "cafe")
    api(owner, tenant).post("/api/locations/", {"name": "Indiranagar", "city": "Bengaluru", "state_code": "29"},
                            format="json")
    with tenant_context(tenant.id):
        actions = list(AuditLog.objects.values_list("action", flat=True))
        assert {"business.created", "location.created"} <= set(actions)
        entry = AuditLog.objects.first()
        with pytest.raises(Exception, match="append-only"), transaction.atomic():
            AuditLog.objects.filter(id=entry.id).update(summary="rewritten")
        with pytest.raises(Exception, match="append-only"), transaction.atomic():
            AuditLog.objects.filter(id=entry.id).delete()


def test_new_business_gets_trial_credits_and_paid_actions_use_them(make_user, make_business, api):
    from metering.credits import TRIAL_CREDITS
    from metering.models import CostEvent, CreditEntry
    from metering.services import record_cost

    owner = make_user("Owner")
    tenant = make_business(owner, "salon")
    with tenant_context(tenant.id, owner.id):
        event = record_cost(feature="ai.chat", provider="bedrock", sku="us.anthropic.claude-sonnet-5-5",
                            quantities={"input_tokens": 3000, "output_tokens": 500}, module="ai", simulated=True)
        assert event.cost_inr_paise > 0 and event.price_verified is False  # placeholder price, flagged
        consume = CreditEntry.objects.get(kind="consume")
        assert consume.cost_event_id == event.id and consume.amount_milli == -2200  # 1200 + 1000 milli-credits
        assert CostEvent.objects.count() == 1
    summary = api(owner, tenant).get("/api/credits/").json()
    assert float(summary["balance"]) == TRIAL_CREDITS - 2.2
    assert summary["by_feature"][0]["label"] == "AI Manager chats"
    assert "cost_inr_paise" not in str(summary) and "paise" not in str(summary)  # clients never see costs


def test_credits_are_hidden_from_roles_without_permission(make_user, make_business, add_member, api):
    owner = make_user("Owner")
    tenant = make_business(owner, "cafe")
    cashier = make_user("Cashier")
    add_member(tenant, cashier, "cashier")
    assert api(cashier, tenant).get("/api/credits/").status_code == 403


@pytest.mark.parametrize("gstin", ["27AAPFU0939F1ZV"])
def test_known_valid_gstin_passes(gstin):
    assert validate_gstin(gstin.lower(), "27") == gstin


def test_gstin_checksum_state_and_format_are_enforced():
    from django.core.exceptions import ValidationError

    body = "29AAAAA0000A1Z"
    good = body + gstin_check_char(body)
    assert validate_gstin(good, "29") == good
    wrong_check = body + ("A" if good[-1] != "A" else "B")
    for bad, state in [(wrong_check, "29"), (good, "27"), ("29AAAA0000A1Z5", "29")]:
        with pytest.raises(ValidationError):
            validate_gstin(bad, state)
