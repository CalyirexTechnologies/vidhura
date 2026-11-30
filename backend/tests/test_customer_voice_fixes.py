"""Adding customers by voice: a number that's already saved uses that record (nothing to fix), and a spoken name finds
the customer even when it's spelled differently."""

import pytest

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_a_customer_draft_for_a_saved_number_uses_the_existing_record(shop, api, model):  # noqa: F811
    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    saved = owner.post("/api/customers/", {"name": "Preetha Shenoy", "phone": "9845011111"}, format="json").json()
    script.append(reply([Block(type="tool_use", id="t1", name="prepare_records", input={"records": [
        {"kind": "customer", "values": {"name": "Preeta", "phone": "98450 11111"}},
        {"kind": "customer", "values": {"name": "Vijaya", "phone": "98450 22222"}},
    ]})], "tool_use"))
    drafts = owner.post("/api/ai/entries/read/", {"text": "Add Preeta 98450 11111 and Vijaya 98450 22222"},
                        format="json").json()
    both = owner.post("/api/ai/entries/approve-all/", {"ids": [d["id"] for d in drafts]}, format="json")
    assert both.status_code == 200, both.json()
    assert not both.json()["failed"], both.json()
    rows = {d["title"]: d for d in owner.get("/api/ai/entries/?status=all").json()}
    assert rows["Preeta"]["status"] == "saved" and rows["Preeta"]["result_id"] == saved["id"]
    assert "Already a customer: Preetha Shenoy" in rows["Preeta"]["note"]
    assert rows["Vijaya"]["status"] == "saved"  # the duplicate didn't stop the next one
    names = [c["name"] for c in owner.get("/api/customers/").json()]
    assert names.count("Preetha Shenoy") == 1 and "Vijaya" in names


def test_a_spoken_name_finds_the_customer_spelled_differently(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    owner.post("/api/customers/", {"name": "Preetha Shenoy", "phone": "9845033333"}, format="json")
    owner.post("/api/customers/", {"name": "Kavya Rao", "phone": "9845044444"}, format="json")
    found = [c["name"] for c in owner.get("/api/customers/?q=Preeta").json()]
    assert found == ["Preetha Shenoy"]
    assert [c["name"] for c in owner.get("/api/customers/?q=44444").json()] == ["Kavya Rao"]  # numbers still exact
    assert owner.get("/api/customers/?q=Nobody").json() == []
