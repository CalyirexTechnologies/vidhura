"""Proof photos on checklists: a photo step can't be ticked without its photo; workers add it on the list's own day,
before its "photos by" time; owners and managers can add it later (marked "added later"); and they see every photo
for a day, while a worker sees only the photos on their own lists."""

from datetime import datetime, time, timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def clock(monkeypatch):
    """clock(9, 30) sets the time to 9:30 today, business local time (clock(9, 30, day=...) for another day)."""
    today = timezone.localdate()

    def at(hh, mm=0, day=None):
        when = timezone.make_aware(datetime.combine(day or today, time(hh, mm)))
        monkeypatch.setattr("django.utils.timezone.now", lambda: when)
        return when

    at.today = today
    return at


@pytest.fixture(autouse=True)
def _private_media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _photo():
    return SimpleUploadedFile("p.jpg", b"\xff\xd8\xff\xe0fake", content_type="image/jpeg")


def _closing(client):
    return next(t for t in client.get("/api/tasks/").json() if t["title"] == "Closing")


def _upload(client, task, item):
    return client.post(f"/api/tasks/{task['id']}/photo/?item={item['id']}", {"photo": _photo()}, format="multipart")


def _item(task_json, item):
    return next(i for i in task_json["items"] if i["id"] == item["id"])


def _local(iso: str):
    return timezone.localtime(datetime.fromisoformat(iso))


def _update(shop, task_id, **fields):  # noqa: F811
    with tenant_context(shop["tenant"].id):
        from tasks.models import Task

        Task.objects.filter(id=task_id).update(**fields)


def _audit(shop, action):  # noqa: F811
    with tenant_context(shop["tenant"].id):
        from audit.models import AuditLog

        return list(AuditLog.objects.filter(action=action).values_list("summary", flat=True))


def test_a_photo_step_cant_be_ticked_without_its_photo(shop, api, clock):  # noqa: F811
    clock(12, 0)
    cashier = api(shop["cashier"], shop["tenant"])
    closing = _closing(cashier)
    kitchen = next(i for i in closing["items"] if i["photo_required"])
    waste = next(i for i in closing["items"] if not i["photo_required"] and not i["reading_label"])
    both = {"items": [{"id": waste["id"], "done": True}, {"id": kitchen["id"], "done": True}]}
    r = cashier.post(f"/api/tasks/{closing['id']}/progress/", both, format="json")
    assert r.status_code == 400 and r.json()["missing"] == [kitchen["text"]]
    assert r.json()["detail"] == f"Take the photo first: {kitchen['text']}."
    assert _item(_closing(cashier), waste)["done"] is False  # nothing in a refused save is kept

    assert _upload(cashier, closing, kitchen).status_code == 200
    r = cashier.post(f"/api/tasks/{closing['id']}/progress/", both, format="json")
    assert r.status_code == 200 and _item(r.json(), kitchen)["done"] is True


def test_proof_photos_go_in_by_the_lists_time_on_its_own_day(shop, api, clock):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    manager = api(shop["manager"], shop["tenant"])
    clock(9, 0)
    closing = _closing(cashier)
    assert _local(closing["proof_by"]).time() == time(23, 0)  # by default: due time 22:30 + 30 minutes' grace

    checklist = next(c for c in owner.get("/api/checklists/").json() if c["name"] == "Closing")
    assert checklist["proof_by"] is None
    r = owner.patch(f"/api/checklists/{checklist['id']}/", {"proof_by": "10:00"}, format="json")
    assert r.status_code == 200 and r.json()["proof_by"] == "10:00:00"
    closing = _closing(cashier)
    assert _local(closing["proof_by"]).time() == time(10, 0)  # today's list takes the new time at once
    first, second = [i for i in closing["items"] if i["photo_required"]]

    clock(9, 45)
    r = _upload(cashier, closing, first)
    assert r.status_code == 200
    saved = _item(r.json(), first)
    assert saved["photo_url"].startswith("/api/files/") and saved["photo_by_name"] == "Cashier"
    assert saved["photo_late"] is False and _local(saved["photo_at"]).time() == time(9, 45)
    assert any(s == f"Photo for Closing: {first['text']}" for s in _audit(shop, "task.photo_added"))

    clock(10, 5)
    r = _upload(cashier, closing, second)
    assert r.status_code == 400
    assert r.json()["detail"] == ("Too late: proof photos for Closing were due by 10:00 today. "
                                  "Ask your manager to add them.")
    assert r.json()["code"] == "proof_closed"
    assert _audit(shop, "task.photo_refused") == [f"Photo refused, too late: Closing: {second['text']}"]
    assert _item(_closing(cashier), second)["photo_url"] == ""

    # The manager can still put it right; it shows as added later, by them.
    r = manager.post(f"/api/tasks/{closing['id']}/photo/?item={second['id']}", {"photo": _photo()}, format="multipart")
    assert r.status_code == 200
    late = _item(r.json(), second)
    assert late["photo_late"] is True and late["photo_by_name"] == "Manager"
    assert f"Photo for Closing: {second['text']} (added later by Manager)" in _audit(shop, "task.photo_added")


def test_another_days_list_takes_photos_only_from_a_manager(shop, api, clock):  # noqa: F811
    cashier, owner = api(shop["cashier"], shop["tenant"]), api(shop["owner"], shop["tenant"])
    clock(9, 0)
    closing = _closing(cashier)
    step = next(i for i in closing["items"] if i["photo_required"])
    yesterday = clock.today - timedelta(days=1)
    _update(shop, closing["id"], run_date=yesterday,
            due_at=timezone.make_aware(datetime.combine(yesterday, time(22, 30))))

    r = _upload(cashier, closing, step)
    assert r.status_code == 400
    assert r.json()["detail"] == (f"Too late: proof photos for Closing were due by 23:00 on {yesterday.day} "
                                  f"{yesterday:%b}. Ask your manager to add them.")

    r = owner.post(f"/api/tasks/{closing['id']}/photo/?item={step['id']}", {"photo": _photo()}, format="multipart")
    assert r.status_code == 200 and _item(r.json(), step)["photo_late"] is True

    # Not before its day either.
    tomorrow = clock.today + timedelta(days=1)
    _update(shop, closing["id"], run_date=tomorrow, due_at=timezone.make_aware(datetime.combine(tomorrow, time(22, 30))))
    r = _upload(cashier, closing, step)
    assert r.status_code == 400 and r.json()["detail"].startswith("Not yet: Closing is for")


def test_proof_photos_by_date_and_who_sees_them(shop, api, clock, make_user, add_member):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    helper_user = make_user("Helper")
    add_member(shop["tenant"], helper_user, "helper")
    helper = api(helper_user, shop["tenant"])
    clock(8, 0)
    closing = _closing(cashier)
    # A morning version of the list: due 9:00 (late after 9:30), photos by 11:00, with three photo steps.
    _update(shop, closing["id"], due_at=clock(9, 0), proof_by=clock(11, 0))
    with tenant_context(shop["tenant"].id):
        from tasks.models import TaskItem

        TaskItem.objects.filter(task_id=closing["id"], text="Lock up").update(photo_required=True)
    closing = _closing(cashier)
    on_time, late, missing = [i for i in closing["items"] if i["photo_required"]]

    clock(9, 10)
    assert _upload(cashier, closing, on_time).status_code == 200
    clock(10, 30)
    assert _upload(cashier, closing, late).status_code == 200  # after 9:30, before 11:00

    day = owner.get(f"/api/tasks/proof/?date={clock.today}").json()
    assert day["date"] == str(clock.today)
    row = next(t for t in day["tasks"] if t["id"] == closing["id"])
    assert _local(row["proof_by"]).time() == time(11, 0) and row["location_name"] == "Main"
    states = {i["id"]: i["state"] for i in row["items"]}
    assert states == {on_time["id"]: "on_time", late["id"]: "late", missing["id"]: "waiting"}
    shot = next(i for i in row["items"] if i["id"] == on_time["id"])
    assert shot["photo_url"].startswith("/api/files/") and shot["photo_by_name"] == "Cashier"
    assert _local(shot["photo_at"]).time() == time(9, 10)

    # Past the deadline: missing, and the manager hears about it on Home.
    clock(11, 30)
    row = next(t for t in owner.get("/api/tasks/proof/").json()["tasks"] if t["id"] == closing["id"])
    assert next(i for i in row["items"] if i["id"] == missing["id"])["state"] == "missing"
    with tenant_context(shop["tenant"].id):
        from home.services import feed

        alert = next(i for i in feed({"tasks.items.manage"}) if i["kind"] == "proof_missing")
        assert alert["title"] == "Photo proof missing: Closing" and "1 photo was due by 11:00" in alert["detail"]
        assert alert["href"] == "/app/todo?tab=proof"

    # The owner adds it afterwards: added later; nothing is missing any more.
    clock(12, 0)
    assert _upload(owner, closing, missing).status_code == 200
    day = owner.get(f"/api/tasks/proof/?date={clock.today}").json()
    row = next(t for t in day["tasks"] if t["id"] == closing["id"])
    assert next(i for i in row["items"] if i["id"] == missing["id"])["state"] == "added_later"
    assert day["totals"]["missing"] == 0 and day["totals"]["added_later"] == 1 and day["totals"]["late"] == 1

    # Another day shows that day's lists only.
    yesterday = owner.get(f"/api/tasks/proof/?date={clock.today - timedelta(days=1)}").json()
    assert yesterday["tasks"] == [] and owner.get("/api/tasks/proof/?date=soon").status_code == 400

    # A list given to one person: the other workers don't see its photos; that person and the owner do.
    with tenant_context(shop["tenant"].id):
        from tenancy.models import Membership

        cashier_member = Membership.objects.get(user=shop["cashier"])
    _update(shop, closing["id"], assignee_member=cashier_member)
    assert closing["id"] not in [t["id"] for t in helper.get("/api/tasks/proof/").json()["tasks"]]
    assert closing["id"] in [t["id"] for t in cashier.get("/api/tasks/proof/").json()["tasks"]]
    assert closing["id"] in [t["id"] for t in owner.get("/api/tasks/proof/").json()["tasks"]]
    # ...nor can they add photos to it.
    assert _upload(helper, closing, missing).status_code == 400
