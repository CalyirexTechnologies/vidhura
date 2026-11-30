"""AI Manager: the tool loop (with a scripted model), metering, proposals that apply and undo cleanly."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from core.context import tenant_context

from .test_sales import bill, line, shop  # noqa: F401 - the shop fixture

pytestmark = pytest.mark.django_db


class Block(SimpleNamespace):
    def model_dump(self, exclude_none=True):
        return {k: v for k, v in vars(self).items() if v is not None}


def reply(content, stop):
    return SimpleNamespace(content=content, stop_reason=stop,
                           usage=SimpleNamespace(input_tokens=1200, output_tokens=150))


@pytest.fixture
def model(monkeypatch):
    """A scripted stand-in for Claude: append replies to `script`; every request lands in `calls`."""
    script, calls = [], []

    class Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return script.pop(0)

    monkeypatch.setattr("ai.llm.client", lambda: SimpleNamespace(messages=Messages()))
    return script, calls


def test_ask_reads_figures_through_tools_replies_in_language_and_is_metered(shop, api, model):  # noqa: F811
    from metering.models import CostEvent

    script, calls = model
    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}])
    script += [reply([Block(type="tool_use", id="t1", name="sales_summary", input={})], "tool_use"),
               reply([Block(type="text", text="ಇಂದು 1 ಬಿಲ್, ₹110.")], "end_turn")]

    r = owner.post("/api/ai/ask/", {"message": "How was today?", "language": "kn"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["reply"] == "ಇಂದು 1 ಬಿಲ್, ₹110." and r.json()["tools_used"] == ["sales_summary"]
    assert "Kannada" in calls[0]["system"] and "Never calculate" in calls[0]["system"]
    result = calls[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and '"sales_rupees": 110' in result["content"]
    with tenant_context(shop["tenant"].id):
        events = CostEvent.objects.filter(feature="ai.chat")
        assert events.count() == 2 and all(e.provider == "bedrock" for e in events)


def test_model_unreachable_is_a_friendly_503(shop, api, monkeypatch):  # noqa: F811
    def broken():
        raise RuntimeError("ExpiredToken")

    monkeypatch.setattr("ai.llm.client", broken)
    r = api(shop["owner"], shop["tenant"]).post("/api/ai/ask/", {"message": "hi"}, format="json")
    assert r.status_code == 503 and r.json()["code"] == "ai_unavailable"


def test_a_cost_rise_becomes_a_price_proposal_that_applies_and_undoes(shop, api):  # noqa: F811
    from catalog.models import Item, PriceChange

    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    dosa = shop["items"]["Masala dosa"]
    for _ in range(6):
        bill(cashier, shop, [line(shop, "Masala dosa")], payments=[{"method": "upi", "amount_paise": 11000}])
    owner.patch(f"/api/catalog/items/{dosa.id}/", {"cost_paise": 5500}, format="json")  # supplier put prices up

    proposals = owner.post("/api/ai/proposals/refresh/").json()
    p = next(x for x in proposals if x["kind"] == "price_change")
    assert p["payload"] == {"item_id": str(dosa.id), "old_price_paise": 11000, "new_price_paise": 13000}
    assert p["impact_paise"] > 0 and p["evidence"]["cost_change"]["new_paise"] == 5500
    assert owner.post("/api/ai/proposals/refresh/").json().count(p) <= 1  # no duplicates

    assert cashier.post(f"/api/ai/proposals/{p['id']}/apply/").status_code == 403
    assert owner.post(f"/api/ai/proposals/{p['id']}/apply/").json()["status"] == "applied"
    with tenant_context(shop["tenant"].id):
        assert Item.objects.get(id=dosa.id).price_paise == 13000
        assert PriceChange.objects.filter(item=dosa, source="ai_proposal").exists()
    assert owner.post(f"/api/ai/proposals/{p['id']}/undo/").json()["status"] == "undone"
    with tenant_context(shop["tenant"].id):
        assert Item.objects.get(id=dosa.id).price_paise == 11000


def test_win_back_goes_only_to_opted_in_regulars_and_can_be_withdrawn(shop, api):  # noqa: F811
    from customers.models import Customer
    from marketing.models import CampaignRecipient, Offer
    from metering.models import CostEvent

    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    away = timezone.now() - timedelta(days=40)
    with tenant_context(shop["tenant"].id):
        for i in range(4):
            Customer.objects.create(phone=f"+9198123456{i:02d}", name=f"Regular {i}", visits=3, spend_paise=60000,
                                    last_visit_at=away, marketing_opt_in=True)
        Customer.objects.create(phone="+919812345699", name="No thanks", visits=5, spend_paise=90000,
                                last_visit_at=away, marketing_opt_in=False)

    proposals = owner.post("/api/ai/proposals/refresh/").json()
    p = next(x for x in proposals if x["kind"] == "win_back")
    assert p["evidence"]["audience"] == 4 and p["evidence"]["assumed_return_rate"] == 0.2

    assert owner.post(f"/api/ai/proposals/{p['id']}/apply/").json()["status"] == "applied"
    with tenant_context(shop["tenant"].id):
        assert CampaignRecipient.objects.filter(status="sent").count() == 4
        assert CostEvent.objects.filter(feature="whatsapp.marketing").count() == 4
        assert Offer.objects.get(code=p["payload"]["offer_code"]).is_active

    assert owner.post(f"/api/ai/proposals/{p['id']}/undo/").json()["status"] == "undone"
    late = bill(cashier, shop, [line(shop, "Masala dosa")], offer_code=p["payload"]["offer_code"],
                payments=[{"method": "upi", "amount_paise": 9900}])
    assert late.status_code == 400  # the offer was withdrawn
