"""Claude through Amazon Bedrock (spec decision 8), behind one function so the provider stays switchable.

When Bedrock can't be reached (an expired event token, network, quota), the same request goes to OpenAI instead:
the same system prompt, messages, tools, images and PDFs, and the answer comes back in Claude's shape, so nothing
that calls create() needs to know. Every call is metered (spec §18): the cost event and the business's credits are
recorded from the usage the API reports. Before a call we check the business has credits for a typical call.
"""

import json
import logging
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field

from django.conf import settings

from metering import credits
from metering.services import record_cost

log = logging.getLogger("ai")
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"


class AIUnavailable(Exception):
    """The model could not be reached (credentials, network, quota)."""


_client = None


def client():
    """The SDK client, created once. Tests replace this function."""
    global _client
    if _client is None:
        from anthropic import AnthropicBedrock

        _client = AnthropicBedrock(aws_region=settings.AI["REGION"])
    return _client


def create(*, feature: str, system: str, messages: list, tools: list | None = None, model: str | None = None,
           max_tokens: int = 1200):
    model = model or settings.AI["MODEL"]
    credits.ensure_available(feature, {"input_tokens": 3000, "output_tokens": max_tokens // 2})
    kwargs = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
    if tools:
        kwargs["tools"] = tools
    try:
        message = client().messages.create(**kwargs)
    except Exception as exc:  # noqa: BLE001 - any SDK/transport error means "not available right now"
        log.warning("AI call failed: %s", exc)
        if not _backup_on():
            raise AIUnavailable(str(exc)) from exc
        return _openai_create(feature=feature, system=system, messages=messages, tools=tools,
                              fast=model == settings.AI.get("FAST_MODEL"), max_tokens=max_tokens)
    usage = message.usage
    record_cost(feature=feature, module="ai", provider="bedrock", sku=model,
                quantities={"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens})
    return message


# ---- the OpenAI backup -------------------------------------------------------------------------------------------

@dataclass
class _Block:
    """A content block shaped like the Anthropic SDK's (text or tool_use)."""

    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: dict = field(default_factory=dict)

    def model_dump(self, exclude_none: bool = False) -> dict:
        d = asdict(self)
        return {"type": "text", "text": d["text"]} if self.type == "text" else {
            "type": "tool_use", "id": d["id"], "name": d["name"], "input": d["input"]}


@dataclass
class _Usage:
    input_tokens: int
    output_tokens: int


@dataclass
class _Message:
    content: list
    stop_reason: str
    usage: _Usage
    model: str
    role: str = "assistant"


def _backup_on() -> bool:
    return bool(settings.AI.get("OPENAI_BACKUP", True) and settings.OPENAI.get("API_KEY"))


def _get(block, key, default=None):
    return block.get(key, default) if isinstance(block, dict) else getattr(block, key, default)


def _part(block) -> dict | None:
    """One Anthropic user content block as an OpenAI content part."""
    kind = _get(block, "type")
    if kind == "text":
        return {"type": "text", "text": _get(block, "text", "")}
    if kind in ("image", "document"):
        src = _get(block, "source") or {}
        media, data = _get(src, "media_type", ""), _get(src, "data", "")
        if kind == "image":
            return {"type": "image_url", "image_url": {"url": f"data:{media};base64,{data}"}}
        return {"type": "file", "file": {"filename": "document.pdf", "file_data": f"data:{media};base64,{data}"}}
    return None


def _to_openai(system: str, messages: list) -> list:
    out = [{"role": "system", "content": system}]
    for m in messages:
        role, content = _get(m, "role"), _get(m, "content")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        blocks = list(content or [])
        if role == "assistant":
            text = "".join(_get(b, "text", "") for b in blocks if _get(b, "type") == "text")
            calls = [{"id": _get(b, "id"), "type": "function",
                      "function": {"name": _get(b, "name"), "arguments": json.dumps(_get(b, "input") or {})}}
                     for b in blocks if _get(b, "type") == "tool_use"]
            msg = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
            continue
        # A user turn: tool results become tool messages (they must follow the assistant's calls), the rest one message.
        parts = []
        for b in blocks:
            if _get(b, "type") == "tool_result":
                res = _get(b, "content")
                if isinstance(res, list):
                    res = "".join(_get(x, "text", "") for x in res)
                out.append({"role": "tool", "tool_call_id": _get(b, "tool_use_id"), "content": str(res or "")})
            else:
                p = _part(b)
                if p:
                    parts.append(p)
        if parts:
            out.append({"role": "user", "content": parts})
    return out


def _openai_create(*, feature: str, system: str, messages: list, tools: list | None, fast: bool, max_tokens: int):
    cfg = settings.AI
    model = cfg.get("OPENAI_FAST_MODEL", "gpt-5.4-mini") if fast else cfg.get("OPENAI_MODEL", "gpt-5.4")
    body = {"model": model, "messages": _to_openai(system, messages),
            # Reasoning tokens count against this budget too, so leave room above what Claude was given.
            "max_completion_tokens": max(2000, max_tokens * 3),
            # Chat completions take function tools only without reasoning; plain answers may think a little.
            "reasoning_effort": "none" if tools else "low"}
    if tools:
        body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                            "parameters": t.get("input_schema") or {"type": "object"}}}
                         for t in tools]
    req = urllib.request.Request(OPENAI_CHAT_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {settings.OPENAI['API_KEY']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = (e.read() or b"")[:300]
        log.warning("OpenAI backup failed %s: %s", e.code, detail)
        raise AIUnavailable(f"backup returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise AIUnavailable(str(e)) from None
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = []
    if msg.get("content"):
        content.append(_Block(type="text", text=msg["content"]))
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {}
        content.append(_Block(type="tool_use", id=call.get("id", ""), name=fn.get("name", ""), input=args))
    usage = data.get("usage") or {}
    u = _Usage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
    record_cost(feature=feature, module="ai", provider="openai", sku=model,
                quantities={"input_tokens": u.input_tokens, "output_tokens": u.output_tokens})
    stop = "tool_use" if msg.get("tool_calls") else "max_tokens" if choice.get("finish_reason") == "length" \
        else "end_turn"
    log.info("AI answered by the OpenAI backup (%s)", model)
    return _Message(content=content, stop_reason=stop, usage=u, model=model)
