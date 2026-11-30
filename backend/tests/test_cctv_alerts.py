"""Camera alerts: dress-code and hygiene rules reach the AI, its rule breaks become alerts above a confidence threshold
(once per rule in a few minutes), with the frame kept as evidence only then. Test feeds stay apart from real ones:
no table changes, no to-dos, nothing on Home, in the AI's answers or in the day's numbers."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db

JPEG = b"\xff\xd8\xff\xe0kitchen-frame"


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def scene(violations=(), tables=(), issues=(), summary="Two cooks at work."):
    return reply([Block(type="tool_use", id="t1", name="report_scene", input={
        "summary": summary, "people": 2, "queue": 0, "tables": list(tables), "issues": list(issues),
        "violations": list(violations)})], "tool_use")


NO_GLOVES = {"rule": "gloves", "person": "person at the prep counter, left, blue shirt",
             "detail": "shaping dough with bare hands", "confidence": 0.9, "severity": "high",
             "box": {"x": 0.2, "y": 0.2, "w": 0.2, "h": 0.6}}
NO_CAP = {"rule": "hair", "person": "person at the stove, right, red T-shirt", "detail": "no cap or hairnet",
          "confidence": 0.8, "severity": "medium"}


def drain(response) -> bytes:
    """A file response's body, with the file closed (Windows keeps open files locked). response.close() would also
    end the test's database connection, so only the file is closed."""
    body = b"".join(response.streaming_content)
    for close in response._resource_closers:
        close()
    response._resource_closers.clear()
    return body


def camera(client, shop, **extra):  # noqa: F811
    body = {"location": str(shop["location"].id), "name": "Kitchen", "area": "kitchen", **extra}
    r = client.post("/api/cctv/cameras/", body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def send(client, cam, **extra):
    frame = SimpleUploadedFile("frame.jpg", JPEG, content_type="image/jpeg")
    r = client.post(f"/api/cctv/cameras/{cam['id']}/check/", {"image": frame, **extra}, format="multipart")
    assert r.status_code == 201, r.json()
    return r.json()


def test_a_test_feed_never_moves_tables_makes_todos_or_reaches_home_or_the_ai(shop, api, model):  # noqa: F811
    from ai import tools
    from audit.models import AuditLog
    from home.services import feed
    from resources.models import Resource
    from tasks.models import Task

    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        table = Resource.objects.get(location=shop["location"], name="Table 3")
        table.status = "in_use"
        table.save()
        tasks_before = Task.objects.count()
    cam = camera(owner, shop, feed_kind="test")
    assert cam["is_test"] and cam["check_every_sec"] == 20  # a test feed checks every 20 s unless told otherwise
    script.append(scene([NO_GLOVES], tables=[{"name": "Table 3", "state": "needs_cleaning"}],
                        issues=[{"kind": "safety", "severity": "high", "detail": "Wet floor by the sink"}]))
    check = send(owner, cam, source="screen")
    assert check["is_test"] and check["actions"] == [] and check["frame_url"]

    alerts = owner.get("/api/cctv/alerts/?test=include").json()
    assert len(alerts) == 1 and alerts[0]["is_test"] and alerts[0]["rule"] == "gloves"
    assert owner.get("/api/cctv/alerts/").json() == []  # real cameras only by default
    assert owner.get("/api/cctv/alerts/?test=only").json()[0]["id"] == alerts[0]["id"]

    with tenant_context(shop["tenant"].id):
        table.refresh_from_db()
        assert table.status == "in_use"  # the test feed saw it dirty; nothing moved
        assert Task.objects.count() == tasks_before
        assert not AuditLog.objects.filter(action="cctv.check").exists()
        assert not [i for i in feed({"floor.cameras.view"}) if i["kind"] == "camera"]
        perms = frozenset({"floor.cameras.view"})
        seen = tools.run("camera_checks", {}, tenant=shop["tenant"], perms=perms)
        assert seen["cameras"] == [] and seen["checks_today"] == 0 and seen["alerts_today"]["count"] == 0
        assert seen["open_issues"] == [] and "test_alerts_today" not in seen
        asked = tools.run("camera_checks", {"include_test": True}, tenant=shop["tenant"], perms=perms)
        assert asked["test_alerts_today"]["count"] == 1 and asked["cameras"][0]["is_test"]
        assert asked["checks_today"] == 0  # the day's numbers stay real-only
        attention = tools.run("needs_attention", {}, tenant=shop["tenant"], perms=perms)
        assert "Kitchen" not in str(attention)
    overview = owner.get("/api/cctv/overview/").json()
    assert overview["cameras"] == [] and overview["alerts_today"]["count"] == 0
    assert owner.get("/api/cctv/overview/?test=include").json()["cameras"][0]["is_test"]


def test_a_test_video_frame_is_always_a_test_even_on_a_live_camera(shop, api, model):  # noqa: F811
    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)
    assert cam["feed_kind"] == "live" and cam["check_every_sec"] == 300
    script.append(scene([NO_GLOVES]))
    check = send(owner, cam, source="video", loop_position="12.5")
    assert check["is_test"] and check["loop_position_sec"] == 12.5
    alert = owner.get("/api/cctv/alerts/?test=only").json()[0]
    assert alert["is_test"] and alert["loop_position_sec"] == 12.5


def test_a_live_rule_break_is_an_alert_on_home_with_a_todo_closed_by_acknowledging(shop, api, model):  # noqa: F811
    from home.services import feed
    from tasks.models import Task

    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)
    script.append(scene([NO_GLOVES, NO_CAP]))
    check = send(owner, cam)
    assert not check["is_test"] and check["frame_url"].startswith("/api/files/")
    alerts = {a["rule"]: a for a in owner.get("/api/cctv/alerts/").json()}
    assert set(alerts) == {"gloves", "hair"} and alerts["gloves"]["screenshot_url"]
    assert alerts["gloves"]["person"].startswith("person at the prep counter")
    with tenant_context(shop["tenant"].id):
        todo = Task.objects.get(title__startswith="Kitchen: no gloves")  # high: a to-do; medium (hair): none
        assert todo.priority == "high" and todo.status == "open"
        assert Task.objects.filter(title__startswith="Kitchen:").count() == 1
        home = [i for i in feed({"floor.cameras.view"}) if i["kind"] == "camera"]
        assert any("bare hands" in i["title"] for i in home)
    r = owner.post(f"/api/cctv/alerts/{alerts['gloves']['id']}/acknowledge/")
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"
    r = owner.post(f"/api/cctv/alerts/{alerts['hair']['id']}/false-alarm/")
    assert r.json()["status"] == "false_alarm"
    with tenant_context(shop["tenant"].id):
        todo.refresh_from_db()
        assert todo.status == "done"
        assert not [i for i in feed({"floor.cameras.view"}) if "bare hands" in i["title"]]  # dealt with
    assert [a["status"] for a in owner.get("/api/cctv/alerts/?status=open").json()] == []


def test_the_rules_reach_the_prompt_and_people_are_never_identified(shop, api, model):  # noqa: F811
    script, calls = model
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop, dress_code={"gloves": True, "uniform": "black apron and black cap", "mask": True,
                                          "hair_covered": False, "no_jewellery": True},
                 rules="No phones at the prep counter")
    assert cam["dress_code"] == {"gloves": True, "uniform": "black apron and black cap", "hair_covered": False,
                                 "mask": True, "no_jewellery": True}
    script.append(scene())
    send(owner, cam)
    text = calls[0]["messages"][0]["content"][1]["text"]
    for words in ("gloves: gloves on whenever someone touches or handles food",
                  "uniform: staff wear black apron and black cap", "mask: a mask over nose and mouth",
                  "jewellery: no rings", "other: No phones at the prep counter", "where they are and what they wear"):
        assert words in text, words
    assert "hair:" not in text
    assert "never identify" in calls[0]["system"] and "never describe faces" in calls[0]["system"]
    assert "violations" in calls[0]["tools"][0]["input_schema"]["properties"]

    plain = camera(owner, shop, name="Dining", area="tables")
    assert plain["dress_code"] == {"gloves": False, "uniform": "", "hair_covered": False, "mask": False,
                                   "no_jewellery": False}
    script.append(scene([NO_GLOVES]))  # no rules set: anything the AI calls a rule break is ignored
    check = send(owner, plain)
    assert "leave violations empty" in calls[1]["messages"][0]["content"][1]["text"]
    assert check["violations"] == [] and not check["frame_url"]
    # A new kitchen camera starts with the kitchen preset.
    assert camera(owner, shop, name="Back kitchen")["dress_code"]["gloves"] is True


def test_violations_are_parsed_and_cleaned():
    from cctv.services import parse_violations

    out = parse_violations([
        {"rule": "gloves", "person": "p1", "detail": "bare hands", "confidence": 85, "severity": "high",
         "box": {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.5}},
        {"rule": "tattoo", "person": "p2", "detail": "x", "confidence": "0.7"},
        {"rule": "hair", "confidence": 0.65, "box": {"x": 0.1, "y": "a"}},
        "nonsense",
    ])
    assert [v["rule"] for v in out] == ["gloves", "other", "hair"]
    assert out[0]["confidence"] == 0.85 and out[0]["box"] == {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.5}
    assert out[1]["confidence"] == 0.7 and out[1]["severity"] == "medium"  # the rule's default severity
    assert out[2]["box"] is None and out[2]["person"] == "a person" and out[2]["detail"] == "hair not covered"


def test_only_rule_breaks_at_or_above_the_threshold_become_alerts(shop, api, model):  # noqa: F811
    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)
    unsure = {**NO_GLOVES, "confidence": 0.59}
    sure = {**NO_CAP, "confidence": 0.6}
    script.append(scene([unsure, sure]))
    check = send(owner, cam)
    assert [(v["rule"], v["alert"]) for v in check["violations"]] == [("gloves", False), ("hair", True)]
    assert [a["rule"] for a in owner.get("/api/cctv/alerts/").json()] == ["hair"]

    owner.patch(f"/api/cctv/cameras/{cam['id']}/", {"alert_confidence": 0.8, "repeat_after_min": 1}, format="json")
    script.append(scene([{**NO_GLOVES, "confidence": 0.75}]))
    check = send(owner, cam)
    assert not check["violations"][0]["alert"] and not check["frame_url"]
    assert len(owner.get("/api/cctv/alerts/").json()) == 1
    assert owner.patch(f"/api/cctv/cameras/{cam['id']}/", {"alert_confidence": 0.2},
                       format="json").status_code == 400


def test_the_same_rule_is_not_raised_again_within_the_window(shop, api, model):  # noqa: F811
    from cctv.models import Alert

    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)  # repeat_after_min defaults to 5
    script += [scene([NO_GLOVES, {**NO_GLOVES, "person": "person at the sink"}]), scene([NO_GLOVES]),
               scene([NO_GLOVES, NO_CAP])]
    send(owner, cam)
    first = owner.get("/api/cctv/alerts/").json()
    assert len(first) == 1 and first[0]["detail"].endswith("(and 1 more)")  # two people, one alert
    send(owner, cam)
    send(owner, cam)
    assert sorted(a["rule"] for a in owner.get("/api/cctv/alerts/").json()) == ["gloves", "hair"]
    with tenant_context(shop["tenant"].id):
        Alert.objects.update(created_at=timezone.now() - timedelta(minutes=6))
    script.append(scene([NO_GLOVES]))
    send(owner, cam)
    assert [a["rule"] for a in owner.get("/api/cctv/alerts/").json()].count("gloves") == 2


def test_a_frame_is_kept_only_with_a_rule_break_behind_a_short_signed_link(shop, api, model, settings):  # noqa: F811
    from cctv.models import Check

    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)
    script += [scene(), scene([NO_GLOVES])]
    clean = send(owner, cam)
    flagged = send(owner, cam)
    assert clean["frame_url"] == "" and flagged["frame_url"]
    with tenant_context(shop["tenant"].id):
        assert Check.objects.get(id=clean["id"]).frame.name == ""
        kept = Check.objects.get(id=flagged["id"]).frame.name
    assert kept.startswith("cctv/frames/") and (settings.MEDIA_ROOT / kept).read_bytes() == JPEG
    r = api().get(flagged["frame_url"])
    assert r.status_code == 200 and r["Content-Type"] == "image/jpeg" and drain(r) == JPEG
    assert api().get(flagged["frame_url"][:-6] + "xxxxx/").status_code == 404  # a tampered link
    assert api().get(f"/media/{kept}").status_code == 404  # never public


def test_old_screenshots_are_deleted_by_retention(shop, api, model, settings):  # noqa: F811
    from cctv.models import Check
    from cctv.services import cleanup_evidence

    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    live, test = camera(owner, shop), camera(owner, shop, name="Demo", feed_kind="test")
    script += [scene([NO_GLOVES]), scene([NO_CAP]), scene([NO_GLOVES])]
    a, b, c = send(owner, live), send(owner, live), send(owner, test)
    now = timezone.now()
    with tenant_context(shop["tenant"].id):
        Check.objects.filter(id=a["id"]).update(created_at=now - timedelta(days=8))  # live, past 7 days
        Check.objects.filter(id=b["id"]).update(created_at=now - timedelta(days=2))  # live, inside 7 days
        Check.objects.filter(id=c["id"]).update(created_at=now - timedelta(days=2))  # test, past 1 day
        names = {k: Check.objects.get(id=x["id"]).frame.name for k, x in (("a", a), ("b", b), ("c", c))}
        assert cleanup_evidence() == 2
        left = {k: Check.objects.get(id=x["id"]).frame.name for k, x in (("a", a), ("b", b), ("c", c))}
    assert left == {"a": "", "b": names["b"], "c": ""}
    assert not (settings.MEDIA_ROOT / names["a"]).exists() and (settings.MEDIA_ROOT / names["b"]).exists()
    alerts = owner.get("/api/cctv/alerts/?test=include&days=30").json()
    assert len(alerts) == 3 and sum(1 for x in alerts if x["screenshot_url"]) == 1  # alerts stay, pictures go


def test_another_business_never_sees_or_touches_these_alerts(shop, api, model, make_user, make_business):  # noqa: F811
    script, _ = model
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)
    script.append(scene([NO_GLOVES]))
    send(owner, cam)
    alert = owner.get("/api/cctv/alerts/").json()[0]
    other_owner = make_user("Other")
    other = api(other_owner, make_business(other_owner, "cafe", "Other Cafe"))
    assert other.get("/api/cctv/alerts/?test=include").json() == []
    assert other.post(f"/api/cctv/alerts/{alert['id']}/acknowledge/").status_code == 404
    assert other.get(f"/api/cctv/cameras/{cam['id']}/checks/").status_code == 404
    assert owner.get("/api/cctv/alerts/").json()[0]["status"] == "open"
    cashier = api(shop["cashier"], shop["tenant"])  # sees only cameras meant for everyone at work
    assert cashier.get("/api/cctv/alerts/").json() == []
    assert cashier.post(f"/api/cctv/alerts/{alert['id']}/false-alarm/").status_code == 404


def test_a_test_video_makes_a_test_feed_and_plays_from_a_signed_link(shop, api, settings):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)
    bad = SimpleUploadedFile("clip.avi", b"RIFF", content_type="video/x-msvideo")
    assert owner.post(f"/api/cctv/cameras/{cam['id']}/video/", {"video": bad}, format="multipart").status_code == 400
    clip = SimpleUploadedFile("clip.webm", b"\x1aE\xdf\xa3webm", content_type="video/webm")
    r = owner.post(f"/api/cctv/cameras/{cam['id']}/video/", {"video": clip}, format="multipart")
    assert r.status_code == 200 and r.json()["feed_kind"] == "test" and r.json()["has_test_video"]
    played = api().get(r.json()["test_video_url"])
    assert played.status_code == 200 and played["Content-Type"] == "video/webm"
    assert drain(played).startswith(b"E")
    assert owner.patch(f"/api/cctv/cameras/{cam['id']}/", {"feed_kind": "live"}, format="json").status_code == 400
    r = owner.delete(f"/api/cctv/cameras/{cam['id']}/video/")
    assert r.status_code == 200 and not r.json()["has_test_video"] and r.json()["feed_kind"] == "test"
    assert owner.patch(f"/api/cctv/cameras/{cam['id']}/", {"feed_kind": "live"}, format="json").json()["feed_kind"] == "live"


def test_interval_limits_and_the_cost_estimate(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    cam = camera(owner, shop)
    for sec, ok in ((9, False), (10, True), (600, True), (601, False)):
        r = owner.patch(f"/api/cctv/cameras/{cam['id']}/", {"check_every_sec": sec}, format="json")
        assert (r.status_code == 200) is ok, (sec, r.json())
    setup = owner.get("/api/cctv/cameras/setup/").json()
    assert setup["basis"] == "typical" and setup["presets"]["kitchen"]["uniform"] == "Apron and cap"
    assert setup["min_seconds"] == 10 and setup["max_seconds"] == 600 and setup["test_default_seconds"] == 20
    # 1800 input x 0.05 + 400 output x 0.25 = 190 milli-credits a check; every 600 s is 6 checks an hour.
    assert setup["credits_per_check"] == "0.190"
    listed = {c["id"]: c for c in owner.get("/api/cctv/cameras/").json()}
    assert listed[cam["id"]]["credits_per_hour"] == "1.140"
