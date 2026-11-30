"""Conversation history: each person's own chats with Vidhura (Ask page) and Focus visits."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401 - the scripted model fixture
from .test_sales import shop  # noqa: F401 - the shop fixture

pytestmark = pytest.mark.django_db

URL = "/api/ai/conversations/"


def start(client, **body):
    r = client.post(URL, body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def append(client, cid, *messages):
    return client.post(f"{URL}{cid}/messages/", {"messages": list(messages)}, format="json")


def test_start_append_list_and_open(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    cid = start(owner, source="focus", language="hi")
    assert owner.get(URL).json()["results"] == []  # nothing said yet: not worth a row

    r = append(owner, cid, {"role": "assistant", "text": "Two things need you.", "card": {"kind": "attention"}},
               {"role": "user", "text": "  How were sales today?  "},
               {"role": "assistant", "text": "₹1,200 so far.", "card": {"kind": "sales_summary", "title": "बिक्री"}},
               {"role": "user", "text": ""})  # nothing heard: skipped
    assert r.status_code == 200, r.json()
    assert r.json()["message_count"] == 3 and r.json()["title"] == "How were sales today?"
    append(owner, cid, {"role": "user", "text": "And yesterday?"})

    listed = owner.get(URL).json()
    assert listed["count"] == 1
    row = listed["results"][0]
    assert (row["id"], row["source"], row["language"], row["message_count"]) == (cid, "focus", "hi", 4)
    # The row shows both sides of the latest exchange: what the person said, and Vidhura's latest reply.
    assert (row["last_question"], row["snippet"]) == ("And yesterday?", "₹1,200 so far.")
    assert row["location"] == str(shop["location"].id) and row["has_voice"] is False

    detail = owner.get(f"{URL}{cid}/").json()
    assert [(m["role"], m["text"]) for m in detail["messages"]] == [
        ("assistant", "Two things need you."), ("user", "How were sales today?"), ("assistant", "₹1,200 so far."),
        ("user", "And yesterday?")]
    assert detail["messages"][0]["card"] == {"kind": "attention", "title": "Needs attention"}
    assert detail["messages"][2]["card"] == {"kind": "sales_summary", "title": "बिक्री"}

    ask_id = start(owner)
    append(owner, ask_id, {"role": "user", "text": "Which of my dishes make the least money after the supplier "
                                                   "put the prices of oil and rice up last week?"})
    rows = owner.get(URL).json()["results"]
    assert [r["id"] for r in rows] == [ask_id, cid]  # newest first
    assert len(rows[0]["title"]) <= 60 and rows[0]["title"].endswith("…")
    assert [r["id"] for r in owner.get(URL, {"source": "focus"}).json()["results"]] == [cid]
    assert [r["id"] for r in owner.get(URL, {"source": "ask"}).json()["results"]] == [ask_id]

    r = append(owner, ask_id, {"role": "assistant", "text": "Two things:\n- Paneer is low\n- **Cash** was short"})
    assert r.json()["snippet"] == "Two things: Paneer is low Cash was short"

    assert append(owner, cid, {"role": "system", "text": "x"}).status_code == 400
    assert owner.post(f"{URL}{cid}/messages/", {"messages": []}, format="json").status_code == 400


def test_nobody_else_sees_or_opens_a_conversation_not_even_the_owner(shop, api, model):  # noqa: F811
    owner, manager = api(shop["owner"], shop["tenant"]), api(shop["manager"], shop["tenant"])
    mine = start(manager)
    append(manager, mine, {"role": "user", "text": "Who was late today?"})
    theirs = start(owner)
    append(owner, theirs, {"role": "user", "text": "What is my profit this month?"})

    assert [r["id"] for r in manager.get(URL).json()["results"]] == [mine]
    assert [r["id"] for r in owner.get(URL).json()["results"]] == [theirs]  # an owner doesn't see staff chats
    assert owner.get(URL, {"q": "late"}).json()["results"] == []
    for client, other in ((manager, theirs), (owner, mine)):
        assert client.get(f"{URL}{other}/").status_code == 404
        assert client.patch(f"{URL}{other}/", {"title": "Mine now"}, format="json").status_code == 404
        assert append(client, other, {"role": "user", "text": "hello"}).status_code == 404
        assert client.delete(f"{URL}{other}/").status_code == 404
        r = client.post("/api/ai/ask/", {"message": "go on", "conversation": other}, format="json")
        assert r.status_code == 404
    assert owner.get(f"{URL}not-a-uuid/").status_code == 404
    with tenant_context(shop["tenant"].id):
        from ai.models import Conversation

        assert Conversation.objects.get(id=mine).message_count == 1
        assert Conversation.objects.get(id=theirs).title == "What is my profit this month?"


def test_ask_saves_both_turns_and_carries_on_with_the_saved_history(shop, api, model):  # noqa: F811
    script, calls = model
    owner = api(shop["owner"], shop["tenant"])
    script += [reply([Block(type="tool_use", id="t1", name="sales_summary", input={})], "tool_use"),
               reply([Block(type="text", text="No bills yet today.")], "end_turn")]
    r = owner.post("/api/ai/ask/", {"message": "[Screen: Sell] How was today?"}, format="json")
    assert r.status_code == 200, r.json()
    cid = r.json()["conversation"]
    assert r.json()["reply"] == "No bills yet today." and r.json()["credits_used"]

    detail = owner.get(f"{URL}{cid}/").json()
    assert detail["source"] == "ask" and detail["title"] == "How was today?"
    assert [(m["role"], m["text"]) for m in detail["messages"]] == [("user", "How was today?"),
                                                                     ("assistant", "No bills yet today.")]
    assert detail["messages"][1]["card"] == {"kind": "sales_summary", "title": "Sales"}
    assert [r.json()["question_message"], r.json()["answer_message"]] == [m["id"] for m in detail["messages"]]

    # Carrying on: the saved messages are the history, whatever an old client sends as `history`.
    script.append(reply([Block(type="text", text="Yesterday was ₹0 too.")], "end_turn"))
    r = owner.post("/api/ai/ask/", {"message": "And yesterday?", "conversation": cid,
                                    "history": [{"role": "user", "text": "something else"}]}, format="json")
    assert r.status_code == 200 and r.json()["conversation"] == cid
    sent = calls[-1]["messages"]
    assert [(m["role"], m["content"]) for m in sent] == [("user", "How was today?"),
                                                         ("assistant", "No bills yet today."),
                                                         ("user", "And yesterday?")]
    assert owner.get(f"{URL}{cid}/").json()["message_count"] == 4
    assert owner.get(URL).json()["count"] == 1

    # An old client with only `history`: still read, and a new conversation is started.
    script.append(reply([Block(type="text", text="Sure.")], "end_turn"))
    r = owner.post("/api/ai/ask/", {"message": "Thanks", "history": [{"role": "user", "text": "Hi"},
                                                                     {"role": "assistant", "text": "Hello!"}]},
                   format="json")
    assert r.json()["conversation"] != cid
    assert [m["content"] for m in calls[-1]["messages"]] == ["Hi", "Hello!", "Thanks"]

    # Focus keeps its own visit: a question from there isn't saved unless it names the conversation.
    script.append(reply([Block(type="text", text="All good.")], "end_turn"))
    r = owner.post("/api/ai/ask/", {"message": "Anything?", "screen": "focus", "spoken": True}, format="json")
    assert r.status_code == 200 and "conversation" not in r.json()
    visit = start(owner, source="focus")
    script.append(reply([Block(type="text", text="Nothing new.")], "end_turn"))
    r = owner.post("/api/ai/ask/", {"message": "Anything else?", "screen": "focus", "conversation": visit},
                   format="json")
    assert r.json()["conversation"] == visit
    assert owner.get(f"{URL}{visit}/").json()["message_count"] == 2
    assert owner.get(URL).json()["count"] == 3


def test_a_failed_answer_is_not_saved(shop, api, monkeypatch):  # noqa: F811
    def broken():
        raise RuntimeError("ExpiredToken")

    monkeypatch.setattr("ai.llm.client", broken)
    owner = api(shop["owner"], shop["tenant"])
    assert owner.post("/api/ai/ask/", {"message": "hi"}, format="json").status_code == 503
    assert owner.get(URL).json()["count"] == 0


def test_rename_and_delete(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    old = start(owner)
    append(owner, old, {"role": "user", "text": "Stock check"}, {"role": "assistant", "text": "Milk is low."})
    new = start(owner)
    append(owner, new, {"role": "user", "text": "GST this month"})

    r = owner.patch(f"{URL}{old}/", {"title": "  Milk   order  "}, format="json")
    assert r.status_code == 200 and r.json()["title"] == "Milk order"
    assert [x["id"] for x in owner.get(URL).json()["results"]] == [new, old]  # renaming doesn't move it up
    assert owner.patch(f"{URL}{old}/", {"title": ""}, format="json").status_code == 400
    append(owner, old, {"role": "user", "text": "Order 10 litres"})
    assert owner.get(f"{URL}{old}/").json()["title"] == "Milk order"  # a name given stays

    assert owner.delete(f"{URL}{old}/").status_code == 204
    assert owner.get(f"{URL}{old}/").status_code == 404
    assert [x["id"] for x in owner.get(URL).json()["results"]] == [new]
    with tenant_context(shop["tenant"].id):
        from ai.models import ConversationMessage

        assert not ConversationMessage.objects.filter(conversation_id=old).exists()


def test_search_finds_words_in_titles_and_messages(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    a = start(owner)
    append(owner, a, {"role": "user", "text": "How much paneer is left?"}, {"role": "assistant", "text": "3 kg."})
    b = start(owner, source="focus")
    append(owner, b, {"role": "user", "text": "Sales today"}, {"role": "assistant", "text": "Filter coffee sold best."})
    c = start(owner)
    append(owner, c, {"role": "user", "text": "Who is on leave?"})

    def found(q, **extra):
        return {x["id"] for x in owner.get(URL, {"q": q, **extra}).json()["results"]}

    assert found("PANEER") == {a}
    assert found("coffee") == {b}  # in a reply, not the title
    assert found("coffee", source="ask") == set()
    assert found("o") == {a, b, c}
    assert found("biryani") == set()


def test_voice_notes_are_private_play_through_a_signed_link_and_go_with_the_chat(
        shop, api, client, settings, tmp_path, django_capture_on_commit_callbacks):  # noqa: F811
    from django.core.files.storage import default_storage

    settings.MEDIA_ROOT = tmp_path
    owner, manager = api(shop["owner"], shop["tenant"]), api(shop["manager"], shop["tenant"])
    cid = start(manager, source="focus")
    r = append(manager, cid, {"role": "user", "text": "How were sales?"}, {"role": "user", "text": ""},
               {"role": "assistant", "text": "₹1,200 so far."})
    asked, skipped, answered = r.json()["message_ids"]
    assert asked and answered and skipped is None

    said = SimpleUploadedFile("q.webm", b"OggS spoken question", content_type="audio/webm;codecs=opus")
    up = manager.post(f"{URL}{cid}/messages/{asked}/audio/", {"audio": said, "seconds": "3.44"}, format="multipart")
    assert up.status_code == 201, up.json()
    assert up.json()["audio_seconds"] == 3.4 and up.json()["audio_url"].startswith("/api/files/")
    read_aloud = SimpleUploadedFile("a.mp3", b"ID3 reply read aloud", content_type="audio/mpeg")
    assert manager.post(f"{URL}{cid}/messages/{answered}/audio/", {"audio": read_aloud},
                        format="multipart").status_code == 201

    for bad in (SimpleUploadedFile("x.html", b"<script>", content_type="text/html"),
                SimpleUploadedFile("x.wav", b"RIFF", content_type="audio/wav"),
                SimpleUploadedFile("big.webm", b"0" * 8_000_001, content_type="audio/webm")):
        assert manager.post(f"{URL}{cid}/messages/{asked}/audio/", {"audio": bad},
                            format="multipart").status_code == 400

    detail = manager.get(f"{URL}{cid}/").json()
    question, answer = detail["messages"]
    assert question["audio_seconds"] == 3.4 and answer["audio_seconds"] is None
    opened = client.get(question["audio_url"])  # the signed link is the permission, for 15 minutes
    assert opened.status_code == 200 and opened["Content-Type"] == "audio/webm"
    assert b"".join(opened.streaming_content) == b"OggS spoken question"
    assert client.get(answer["audio_url"])["Content-Type"] == "audio/mpeg"
    with tenant_context(shop["tenant"].id):
        from ai.models import ConversationMessage

        names = [m.audio.name for m in ConversationMessage.objects.filter(conversation_id=cid)]
    assert all(n.startswith("voice/") for n in names) and all(default_storage.exists(n) for n in names)
    assert client.get(f"/media/{names[0]}").status_code == 404  # never public
    assert manager.get(URL).json()["results"][0]["has_voice"] is True

    # Nobody else reaches them, the owner included.
    assert owner.get(f"{URL}{cid}/").status_code == 404
    again = SimpleUploadedFile("q.webm", b"overwrite", content_type="audio/webm")
    assert owner.post(f"{URL}{cid}/messages/{asked}/audio/", {"audio": again}, format="multipart").status_code == 404
    other = start(manager)
    assert manager.post(f"{URL}{other}/messages/{asked}/audio/", {"audio": again},
                        format="multipart").status_code == 404  # a message from another conversation
    assert manager.post(f"{URL}{cid}/messages/nope/audio/", {"audio": again}, format="multipart").status_code == 404

    with django_capture_on_commit_callbacks(execute=True):
        assert manager.delete(f"{URL}{cid}/").status_code == 204
    assert not any(default_storage.exists(n) for n in names)  # the voice notes went with it
    assert client.get(question["audio_url"]).status_code == 404
