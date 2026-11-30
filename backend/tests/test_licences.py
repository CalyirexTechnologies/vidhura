"""Licences & renewals: status from the expiry date, exactly one renewal task on To-do while a licence is due, overdue
once it has expired, closed by a renewal; Home warns a week ahead; only owners and managers see or change licences;
licence documents stay private."""

from datetime import date, timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from compliance.models import Licence
from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _private_media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _in(days: int) -> str:
    return (timezone.localdate() + timedelta(days=days)).isoformat()


def _add(client, **fields):
    body = {"kind": "fssai", "number": "DEMO-1", "expires_on": _in(200), **fields}
    return client.post("/api/licences/", body, format="json")


def _renewals(client) -> list[dict]:
    return [t for t in client.get("/api/tasks/").json() if t["kind"] == "system"]


def _audit(shop, action):  # noqa: F811
    with tenant_context(shop["tenant"].id):
        from audit.models import AuditLog

        return list(AuditLog.objects.filter(action=action).values_list("summary", flat=True))


def test_status_follows_the_expiry_date_and_the_reminder_window():
    today = date(2026, 11, 22)
    lic = Licence(kind="trade", expires_on=date(2027, 1, 31), remind_days_before=30)
    assert lic.status(today) == "ok" and lic.days_left(today) == 70 and lic.remind_from() == date(2027, 1, 1)
    assert lic.status(date(2027, 1, 1)) == "expiring" and lic.in_window(date(2027, 1, 1))
    assert lic.status(date(2027, 1, 31)) == "expiring"  # still valid on its last day
    assert lic.status(date(2027, 2, 1)) == "expired" and lic.days_left(date(2027, 2, 3)) == -3
    gst = Licence(kind="gst", expires_on=None)
    assert gst.status(today) == "ok" and gst.days_left(today) is None and not gst.in_window(today)


def test_adding_checks_the_kind_and_dates(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    assert _add(owner, kind="custom").status_code == 400  # a custom one needs a name
    r = _add(owner, kind="trade", expires_on=None)
    assert r.status_code == 400 and "expires_on" in r.json()
    r = _add(owner, issued_on=_in(10), expires_on=_in(5))
    assert r.status_code == 400 and "issued_on" in r.json()
    gst = _add(owner, kind="gst", number="DEMO-GSTIN", expires_on=_in(30)).json()
    assert gst["expires_on"] is None and gst["expires"] is False and gst["status"] == "ok" and gst["task"] is None
    lift = _add(owner, kind="custom", name="Lift safety certificate", location=str(shop["location"].id)).json()
    assert lift["label"] == "Lift safety certificate" and lift["location_name"] == "Main"
    fssai = _add(owner).json()
    assert fssai["remind_days_before"] == 60 and fssai["status"] == "ok" and fssai["label"] == "FSSAI food licence"
    assert fssai["hint"] and fssai["days_left"] == 200
    assert _audit(shop, "licence.added")[0].startswith("Licence added: FSSAI food licence, expires")
    kinds = {k["key"]: k for k in owner.get("/api/licences/catalogue/").json()}
    assert kinds["fssai"]["suggested"] and not kinds["equipment_amc"]["suggested"] and kinds["gst"]["months"] is None


def test_a_licence_in_its_reminder_window_gets_exactly_one_renewal_task(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    later = _add(owner, kind="trade", expires_on=_in(100)).json()
    soon = _add(owner, kind="fssai", expires_on=_in(20), location=str(shop["location"].id)).json()
    assert soon["status"] == "expiring" and later["status"] == "ok"
    assert later["task"] is None and soon["task"]
    first, again = _renewals(owner), _renewals(owner)
    assert len(first) == len(again) == 1 and first[0]["id"] == again[0]["id"] == soon["task"]
    task = first[0]
    expiry = date.fromisoformat(soon["expires_on"])
    assert task["title"] == f"Renew FSSAI food licence: expires {expiry.day} {expiry:%b}"
    assert timezone.localtime(timezone.datetime.fromisoformat(task["due_at"])).date() == expiry
    assert not task["overdue"] and task["link"] == f"/app/settings/licences?licence={soon['id']}"
    with tenant_context(shop["tenant"].id):
        from compliance.services import sync_all
        from tasks.models import Task

        assert sync_all() == 0 and sync_all() == 0  # the nightly run adds nothing more
        assert Task.objects.filter(kind="system", status="open").count() == 1
    # Moving the reminder earlier brings the trade licence in; a second task, still one each.
    owner.patch(f"/api/licences/{later['id']}/", {"remind_days_before": 120}, format="json")
    assert len(_renewals(owner)) == 2
    # The renewal task goes to managers and the owner, never to the counter.
    cashier = api(shop["cashier"], shop["tenant"])
    assert _renewals(cashier) == []
    manager = api(shop["manager"], shop["tenant"])
    assert len(_renewals(manager)) == 2


def test_an_expired_licence_shows_its_task_as_overdue(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    lic = _add(owner, kind="fire_noc", expires_on=_in(-3)).json()
    assert lic["status"] == "expired" and lic["days_left"] == -3
    (task,) = _renewals(owner)
    assert task["overdue"] and task["priority"] == "high" and "Renew fire NOC: expired" in task["title"]
    # It shows on every day's list until it is done, not just the day it was made.
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    assert [t["id"] for t in owner.get(f"/api/tasks/?date={tomorrow}").json() if t["kind"] == "system"] == [task["id"]]
    # Ticking it off on To-do is refused: it closes by entering the new date.
    r = owner.post(f"/api/tasks/{task['id']}/progress/", {"items": [{"id": task["items"][0]["id"], "done": True}],
                                                           "complete": True}, format="json")
    assert r.status_code == 400 and "renewed" in r.json()["detail"]


def test_renewing_closes_the_task(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    lic = _add(owner, kind="fssai", expires_on=_in(-1)).json()
    task_id = lic["task"]
    assert owner.post(f"/api/licences/{lic['id']}/renew/", {"expires_on": _in(-5)}, format="json").status_code == 400
    r = owner.post(f"/api/licences/{lic['id']}/renew/", {"expires_on": _in(365), "number": "DEMO-2"}, format="json")
    assert r.status_code == 200
    renewed = r.json()
    assert renewed["status"] == "ok" and renewed["task"] is None and renewed["number"] == "DEMO-2"
    assert renewed["issued_on"] == timezone.localdate().isoformat() and renewed["renewed_at"]
    tasks = _renewals(owner)
    assert [t["status"] for t in tasks] == ["done"] and tasks[0]["id"] == task_id  # shown as done today
    assert tasks[0]["done_by_name"] == "Owner" and tasks[0]["items"][0]["done"]
    assert _audit(shop, "licence.renewed")[0].startswith("Licence renewed: FSSAI food licence, now valid till")
    # A later expiry typed into the licence (an edit) counts as a renewal too.
    trade = _add(owner, kind="trade", expires_on=_in(10)).json()
    assert trade["task"]
    edited = owner.patch(f"/api/licences/{trade['id']}/", {"expires_on": _in(375)}, format="json").json()
    assert edited["task"] is None and edited["status"] == "ok"
    assert not [t for t in _renewals(owner) if t["status"] == "open"]
    assert len(_audit(shop, "licence.renewed")) == 2
    # Removing a licence drops its open task.
    gone = _add(owner, kind="signage", expires_on=_in(3)).json()
    assert owner.delete(f"/api/licences/{gone['id']}/").status_code == 204
    assert not [t for t in _renewals(owner) if t["status"] == "open"]
    assert _audit(shop, "licence.removed")


def test_home_warns_a_week_ahead_and_after_expiry(shop, api):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    _add(owner, kind="fire_noc", expires_on=_in(-3))
    _add(owner, kind="trade", expires_on=_in(5))
    _add(owner, kind="insurance", expires_on=_in(20))  # on To-do, not yet on Home
    feed = [i for i in owner.get("/api/home/feed/").json() if i["kind"].startswith("licence")]
    assert [(i["title"], i["severity"]) for i in feed] == [("Fire NOC expired 3 days ago", "high"),
                                                          ("Trade licence expires in 5 days", "medium")]
    assert all(i["href"].startswith("/app/settings/licences?licence=") for i in feed)
    home = owner.get("/api/home/feed/").json()
    assert not any(i["kind"] == "checklists_overdue" for i in home)  # renewals aren't counted as checklists
    cashier = api(shop["cashier"], shop["tenant"])
    assert not [i for i in cashier.get("/api/home/feed/").json() if i["kind"].startswith("licence")]


def test_a_cashier_cannot_see_or_change_licences(shop, api):  # noqa: F811
    owner, cashier = api(shop["owner"], shop["tenant"]), api(shop["cashier"], shop["tenant"])
    lic = _add(owner).json()
    assert cashier.get("/api/licences/").status_code == 403
    assert _add(cashier).status_code == 403
    assert cashier.patch(f"/api/licences/{lic['id']}/", {"number": "X"}, format="json").status_code == 403
    assert cashier.post(f"/api/licences/{lic['id']}/renew/", {"expires_on": _in(400)}, format="json").status_code == 403
    manager = api(shop["manager"], shop["tenant"])
    assert manager.patch(f"/api/licences/{lic['id']}/", {"number": "DEMO-9"}, format="json").json()["number"] == "DEMO-9"
    assert _audit(shop, "licence.updated")


def test_the_licence_document_stays_private(shop, api, client):  # noqa: F811
    owner = api(shop["owner"], shop["tenant"])
    lic = _add(owner).json()
    page = SimpleUploadedFile("x.html", b"<script>alert(1)</script>", content_type="text/html")
    assert owner.post(f"/api/licences/{lic['id']}/document/", {"document": page}, format="multipart").status_code == 400
    pdf = SimpleUploadedFile("fssai.pdf", b"%PDF-1.4 fake", content_type="application/pdf")
    r = owner.post(f"/api/licences/{lic['id']}/document/", {"document": pdf}, format="multipart")
    assert r.status_code == 200
    url = r.json()["document_url"]
    assert url.startswith("/api/files/") and r.json()["document_name"].endswith("fssai.pdf")
    opened = client.get(url)
    assert opened.status_code == 200 and opened["Content-Type"] == "application/pdf"
    with tenant_context(shop["tenant"].id):
        name = Licence.objects.get(id=lic["id"]).document.name
    assert name.startswith("licences/") and client.get(f"/media/{name}").status_code == 404  # never public
    cashier = api(shop["cashier"], shop["tenant"])
    assert cashier.get(f"/api/licences/{lic['id']}/").status_code == 403


def test_vidhura_can_find_and_renew_licences():
    from ai import operations

    assert operations.search("which licences expire this month", None, 3)[0][1].id == "licences_list"
    found = [op.id for _, op in operations.search("FSSAI is renewed till next December", None, 3)]
    assert "licences_renew_create" in found
    reg = operations.registry()
    about = reg["licences_renew_create"].about
    assert about.startswith("Mark a licence") and "renewed with its new expiry date" in about
    assert "licences_document_create" not in reg  # a file upload: not by voice
