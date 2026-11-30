"""Detailed checklists: safe ranges that alert, required photos, late marking, sign-off, score and the library."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def _task(client, title):
    return next(t for t in client.get("/api/tasks/").json() if t["title"] == title)


def test_a_fridge_reading_outside_the_safe_range_alerts_the_manager(shop, api, settings, tmp_path):  # noqa: F811
    settings.MEDIA_ROOT = tmp_path
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    opening = _task(owner, "Opening")
    fridge = next(i for i in opening["items"] if i["reading_label"] == "Fridge °C")
    assert fridge["critical"] is True and float(fridge["reading_max"]) == 4 and fridge["help_text"]
    r = owner.post(f"/api/tasks/{opening['id']}/progress/", {"items": [
        {"id": fridge["id"], "done": True, "reading": "7.5 °C"}]}, format="json").json()
    item = next(i for i in r["items"] if i["id"] == fridge["id"])
    assert item["problem"] is True and "outside the safe range 1–4" in item["problem_note"] and r["problems"] == 1
    with tenant_context(shop["tenant"].id):
        from home.services import feed

        alert = next(i for i in feed({"tasks.items.manage"}) if i["kind"] == "checklist_problem")
        assert alert["severity"] == "high" and "fridge" in alert["title"]

    closing = _task(owner, "Closing")
    everything = [{"id": i["id"], "done": True, "reading": "100" if i["reading_label"] else ""} for i in closing["items"]]
    r = owner.post(f"/api/tasks/{closing['id']}/progress/", {"items": everything, "complete": True}, format="json")
    assert r.status_code == 400 and any("Clean kitchen" in m for m in r.json()["missing"])  # photos still needed
    for i in closing["items"]:
        if i["photo_required"]:
            photo = SimpleUploadedFile("p.jpg", b"\xff\xd8\xff\xe0fake", content_type="image/jpeg")
            done = owner.post(f"/api/tasks/{closing['id']}/photo/?item={i['id']}", {"photo": photo}, format="multipart")
            assert done.status_code == 200
    with tenant_context(shop["tenant"].id):
        from tasks.models import Task

        Task.objects.filter(id=closing["id"]).update(due_at=timezone.now() - timedelta(hours=2), needs_signoff=True)
    r = owner.post(f"/api/tasks/{closing['id']}/progress/", {"items": everything, "complete": True}, format="json").json()
    assert r["status"] == "done" and r["late"] is True and r["signed_off_at"] is None
    assert cashier.post(f"/api/tasks/{closing['id']}/sign-off/").status_code == 403
    assert owner.post(f"/api/tasks/{closing['id']}/sign-off/").json()["signed_off_by_name"] == "Owner"
    score = owner.get("/api/tasks/score/?days=1").json()
    row = next(c for c in score["checklists"] if c["checklist"] == "Closing")
    assert row["late"] == 1 and row["score"] == 0 and score["problems_today"][0]["critical"] is True


def test_ready_made_checklists_from_the_library(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    library = {t["key"]: t for t in owner.get("/api/checklists/templates/").json()}
    assert library["fssai_daily"]["installed"] is False and library["temperatures"]["items"] == 5
    made = owner.post("/api/checklists/templates/", {"key": "fssai_daily"}, format="json")
    assert made.status_code == 201
    hot = next(i for i in made.json()["items"] if i["reading_label"] == "Hot-hold °C")
    assert float(hot["reading_min"]) == 63 and hot["reading_max"] is None
    assert owner.post("/api/checklists/templates/", {"key": "fssai_daily"}, format="json").status_code == 400
    assert any(t["title"] == "Food safety (FSSAI) daily" for t in owner.get("/api/tasks/").json())
