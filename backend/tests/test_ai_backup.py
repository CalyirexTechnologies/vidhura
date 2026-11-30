"""When Bedrock can't be reached, the same request (tools, images, history) goes to OpenAI and comes back in Claude's
shape, metered."""

import io
import json

import pytest

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_a_failed_bedrock_call_is_answered_by_the_openai_backup(shop, settings, monkeypatch):  # noqa: F811
    from ai import llm
    from metering.models import CostEvent

    settings.AI = {**settings.AI, "OPENAI_BACKUP": True}
    settings.OPENAI = {**settings.OPENAI, "API_KEY": "test-openai"}

    def broken():
        raise RuntimeError("The security token included in the request is expired")

    monkeypatch.setattr(llm, "client", broken)
    sent = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        sent.update(json.loads(req.data))
        return Resp(json.dumps({"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "sales_summary", "arguments": "{\"day\": \"today\"}"}}]}}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 40}}).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    history = [{"role": "user", "content": [{"type": "text", "text": "Read this bill"},
                                            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAA"}}]},
               {"role": "assistant", "content": [{"type": "tool_use", "id": "t0", "name": "stock_status", "input": {}}]},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t0", "content": "milk 5 L"}]}]
    tools = [{"name": "sales_summary", "description": "Sales", "input_schema": {"type": "object", "properties": {}}}]
    with tenant_context(shop["tenant"].id):
        msg = llm.create(feature="ai.chat", system="You are Vidhura.", messages=history, tools=tools)
        assert msg.stop_reason == "tool_use" and msg.content[0].type == "tool_use"
        assert msg.content[0].name == "sales_summary" and msg.content[0].input == {"day": "today"}
        assert msg.content[0].model_dump()["id"] == "call_1"
        event = CostEvent.objects.get(provider="openai")
        assert event.sku == "gpt-5.4" and event.quantities == {"input_tokens": 900, "output_tokens": 40}
    roles = [m["role"] for m in sent["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert sent["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert sent["messages"][2]["tool_calls"][0]["function"]["name"] == "stock_status"
    assert sent["tools"][0]["function"]["name"] == "sales_summary"


def test_without_the_backup_a_failure_still_says_unavailable(shop, settings, monkeypatch):  # noqa: F811
    from ai import llm

    monkeypatch.setattr(llm, "client", lambda: (_ for _ in ()).throw(RuntimeError("expired")))
    with tenant_context(shop["tenant"].id), pytest.raises(llm.AIUnavailable):
        llm.create(feature="ai.chat", system="s", messages=[{"role": "user", "content": "hi"}])
