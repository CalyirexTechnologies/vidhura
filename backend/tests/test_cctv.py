"""Cameras: a frame read by the AI moves tables along the cleaning cycle and raises hygiene or queue alerts."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.context import tenant_context

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


def test_a_frame_flags_a_table_to_clean_and_a_hygiene_issue(shop, api, model):  # noqa: F811
    from ai import tools
    from home.services import feed
    from resources.models import Resource

    script, calls = model
    owner = api(shop["owner"], shop["tenant"])
    with tenant_context(shop["tenant"].id):
        table = Resource.objects.get(location=shop["location"], name="Table 3")  # from the café starter
        table.status = "in_use"
        table.save()
    cam = owner.post("/api/cctv/cameras/", {"location": str(shop["location"].id), "name": "Dining room",
                                            "area": "tables"}, format="json").json()
    script.append(reply([Block(type="tool_use", id="t1", name="report_scene", input={
        "summary": "Two tables busy; Table 3 has plates left and no guests.", "people": 5, "queue": 0,
        "tables": [{"name": "Table 3", "state": "needs_cleaning"}, {"name": "window table", "state": "in_use"}],
        "issues": [{"kind": "hygiene", "severity": "high", "detail": "Spilled water near the counter"}]})], "tool_use"))
    frame = SimpleUploadedFile("frame.jpg", b"\xff\xd8\xff\xe0frame", content_type="image/jpeg")
    check = owner.post(f"/api/cctv/cameras/{cam['id']}/check/", {"image": frame}, format="multipart").json()
    assert check["actions"] == ["Table 3: needs cleaning (seen on Dining room)"] and check["people"] == 5
    assert "Table 3" in calls[0]["messages"][0]["content"][1]["text"]  # the AI is told the table names
    assert "never identify" in calls[0]["system"]
    with tenant_context(shop["tenant"].id):
        table.refresh_from_db()
        assert table.status == "needs_cleaning"
        items = [i for i in feed({"floor.cameras.view"}) if i["kind"] == "camera"]
        assert items[0]["severity"] == "high" and "Spilled water" in items[0]["title"]
        seen = tools.run("camera_checks", {}, tenant=shop["tenant"], perms=frozenset({"floor.cameras.view"}))
        assert seen["tables_updated_today"] == 1
    cashier = api(shop["cashier"], shop["tenant"])
    assert cashier.post("/api/cctv/cameras/", {"location": str(shop["location"].id), "name": "x"},
                        format="json").status_code == 403
