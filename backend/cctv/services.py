"""What a camera frame shows: tables to clean, queues, hygiene, safety and dress-code rule breaks.

Live cameras: tables move along the cleaning cycle, issues reach Home, rule breaks become alerts (a high one also a
to-do for the outlet's manager). Test feeds (a looping demo video, a shared tab marked test): the same reading and the
same alerts on the Cameras screen, marked is_test, and nothing else: no table changes, no to-dos, nothing on Home, in
the daily report, in the AI's answers or the activity log, and no notifications.

A frame is kept only when it shows a rule break (as the alert's screenshot, private, deleted after a few days).
"""

import base64
import re
from datetime import timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.services import record

from .models import Alert, Camera, Check

RULES = [r for r, _ in Alert.Rule.choices]
SCENE_TOOL = {
    "name": "report_scene",
    "description": "Report what this camera frame shows, for a shop manager.",
    "input_schema": {"type": "object", "properties": {
        "summary": {"type": "string", "description": "One plain sentence about the scene"},
        "people": {"type": "integer", "description": "How many people are visible (a count only)"},
        "queue": {"type": "integer", "description": "People waiting in a line, if any"},
        "open_for_business": {"type": "boolean"},
        "tables": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string", "description": "The table / chair name from the list if you can tell, "
                                                      "else its position, e.g. 'front left table'"},
            "state": {"type": "string", "enum": ["in_use", "needs_cleaning", "clean_empty"]}},
            "required": ["name", "state"]}},
        "issues": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["cleanliness", "hygiene", "safety", "queue", "stock", "staffing",
                                                "other"]},
            "severity": {"type": "string", "enum": ["low", "medium", "high"]},
            "detail": {"type": "string"}}, "required": ["kind", "severity", "detail"]}},
        "violations": {"type": "array", "description": "One entry per person breaking one of the listed dress-code "
                                                       "or hygiene rules (empty when no rules are listed)",
                       "items": {"type": "object", "properties": {
                           "rule": {"type": "string", "enum": RULES},
                           "person": {"type": "string", "description": "Where the person is and what they wear, "
                                                                       "e.g. 'person at the prep counter, left, blue "
                                                                       "shirt'. Never a name or a face."},
                           "detail": {"type": "string", "description": "What is wrong, e.g. 'shaping dough with "
                                                                       "bare hands'"},
                           "confidence": {"type": "number", "description": "0 to 1: how sure you are the rule is "
                                                                           "broken"},
                           "severity": {"type": "string", "enum": ["low", "medium", "high"]},
                           "box": {"type": "object", "description": "Rough box around the person, as fractions "
                                                                    "of the frame (0 to 1), if you can tell",
                                   "properties": {"x": {"type": "number"}, "y": {"type": "number"},
                                                  "w": {"type": "number"}, "h": {"type": "number"}}}},
                           "required": ["rule", "person", "detail", "confidence", "severity"]}},
    }, "required": ["summary", "tables", "issues", "violations"]},
}

AREA_HINTS = {
    "tables": "Look at each table: is someone using it, or has the guest left plates, cups or mess behind "
              "(needs cleaning), or is it clean and empty?",
    "kitchen": "Look for hygiene: clean counters, food covered, nothing on the floor, no pests.",
    "counter": "Look for a queue at the counter, an unattended counter, and a tidy billing area.",
    "entrance": "Count people waiting outside or at the door, and whether the shop looks open.",
    "chairs": "Look at each salon chair or station: in use, needs cleaning (hair, towels, tools left out), or ready.",
    "store": "Look for empty shelves, boxes blocking the way, and anything unsafe or untidy.",
    "other": "Report anything a manager should know.",
}

# Dress-code and hygiene rules. A camera keeps its own; these presets fill the form for its area.
DRESS_KEYS = ("gloves", "uniform", "hair_covered", "mask", "no_jewellery")
NO_RULES = {"gloves": False, "uniform": "", "hair_covered": False, "mask": False, "no_jewellery": False}
DRESS_PRESETS = {
    "kitchen": {"gloves": True, "uniform": "Apron and cap", "hair_covered": True, "mask": False, "no_jewellery": True},
    "counter": {"gloves": True, "uniform": "Apron", "hair_covered": False, "mask": False, "no_jewellery": False},
    "tables": {"gloves": False, "uniform": "Staff T-shirt", "hair_covered": False, "mask": False,
               "no_jewellery": False},
}
DEFAULT_SEVERITY = {"gloves": "high", "hair": "medium", "mask": "medium", "jewellery": "medium", "uniform": "low",
                    "other": "medium"}
RULE_WORDS = {"gloves": "no gloves", "uniform": "not in uniform", "hair": "hair not covered", "mask": "no mask",
              "jewellery": "jewellery or a watch", "other": "rule broken"}


def dress_code(raw) -> dict:
    """A camera's dress code with every key present (missing or wrong-typed values switched off)."""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(NO_RULES)
    for key in DRESS_KEYS:
        if key == "uniform":
            out[key] = str(raw.get(key) or "").strip()[:120]
        else:
            out[key] = raw.get(key) is True
    return out


def rule_lines(camera: Camera) -> list[str]:
    """The camera's rules, as the AI reads them."""
    d = dress_code(camera.dress_code)
    lines = []
    if d["gloves"]:
        lines.append("gloves: gloves on whenever someone touches or handles food")
    if d["uniform"]:
        lines.append(f"uniform: staff wear {d['uniform']}")
    if d["hair_covered"]:
        lines.append("hair: hair covered with a cap or a hairnet")
    if d["mask"]:
        lines.append("mask: a mask over nose and mouth")
    if d["no_jewellery"]:
        lines.append("jewellery: no rings, bangles, bracelets or watches while preparing food")
    if camera.rules.strip():
        lines.append(f"other: {camera.rules.strip()}")
    return lines


def prompt_for(camera: Camera, resources: list[str]) -> str:
    rules = rule_lines(camera)
    hint = AREA_HINTS.get(camera.area, "")
    if camera.area == "kitchen" and not rules:
        hint += " Also caps or hairnets, and gloves where food is handled."
    seats = camera.area in ("tables", "chairs")
    text = (f"Camera: {camera.name} ({camera.get_area_display()}). {hint}\n"
            + (f"Tables / chairs at this location: {', '.join(resources)}.\n" if resources and seats else "")
            + ("" if seats else "This camera does not look at tables: leave tables empty.\n")
            + "Issues are real problems only; never list something that is fine (like 'no pests visible').\n")
    if rules:
        text += ("Dress-code and hygiene rules for people working here (rule key: rule):\n- " + "\n- ".join(rules)
                 + "\nFor each person who is breaking one of these rules, add one entry to violations with that rule "
                   "key. Add nothing for a rule the person is following: gloves of any colour (blue, black, white, "
                   "clear) on the hands meet the gloves rule, and a cap, hairnet or bandana meets the hair rule. "
                   "Describe the person only by where they are and what they wear, e.g. 'person at the prep counter, "
                   "left, blue shirt'. Never name, identify or describe anyone's face. Confidence is how sure you are "
                   "the rule is broken: lower it when the view is blurred, far away or the hands are hidden. Severity: "
                   "high for bare hands on food, medium for uncovered hair, a missing mask or jewellery near food, "
                   "low for uniform. Give a rough box around the person (x, y, w, h as fractions of the frame) when "
                   "you can. Customers are not staff: these rules are for people working here. Rule breaks go in "
                   "violations only, not in issues.\n")
    else:
        text += "No dress-code rules are set: leave violations empty.\n"
    return text + "Call report_scene."


def _num(value, lo: float, hi: float) -> float | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, n))


def parse_violations(raw) -> list[dict]:
    """The AI's rule breaks, cleaned: known rules, confidence 0 to 1 (85 is read as 0.85), a box only if it is sane."""
    out = []
    for v in raw if isinstance(raw, list) else []:
        if not isinstance(v, dict):
            continue
        rule = v.get("rule") if v.get("rule") in RULES else "other"
        conf = _num(v.get("confidence"), 0, 100)
        conf = 0.0 if conf is None else (conf / 100 if conf > 1 else conf)
        sev = v.get("severity") if v.get("severity") in ("low", "medium", "high") else DEFAULT_SEVERITY[rule]
        box = None
        b = v.get("box")
        if isinstance(b, dict):
            nums = {k: _num(b.get(k), 0, 1) for k in ("x", "y", "w", "h")}
            if all(n is not None for n in nums.values()) and nums["w"] > 0 and nums["h"] > 0:
                box = {k: round(n, 3) for k, n in nums.items()}
        out.append({"rule": rule, "person": str(v.get("person") or "a person")[:160],
                    "detail": str(v.get("detail") or RULE_WORDS[rule])[:240], "confidence": round(conf, 2),
                    "severity": sev, "box": box})
    return out[:12]


def analyse(camera: Camera, image: bytes, media_type: str, membership, *, source: str = "",
            loop_position: float | None = None) -> Check:
    from ai import llm
    from resources.models import Resource

    # A test video is always a test feed, whatever the camera says; a camera marked test is a test feed whatever
    # the page sends.
    is_test = camera.is_test or source == "video"
    resources = list(Resource.objects.filter(location_id=camera.location_id, is_active=True).values_list("name",
                                                                                                         flat=True))
    message = llm.create(
        feature="ai.vision", model=settings.AI["FAST_MODEL"], max_tokens=1200, tools=[SCENE_TOOL],
        system="You check CCTV frames for a small Indian business. Report only what you can see. Count people but "
               "never identify or name anyone, and never describe faces: describe a person only by where they are "
               "and what they wear. Keep details short and practical.",
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.b64encode(image).decode()}},
            {"type": "text", "text": prompt_for(camera, resources)}]}],
    )
    data = next((dict(b.input or {}) for b in message.content if getattr(b, "type", "") == "tool_use"), None)
    if data is None:
        raise ValidationError({"detail": "Couldn't read that frame. Try again with the camera steady."})
    tables = [{"name": str(t.get("name", ""))[:60], "state": t.get("state")} for t in data.get("tables") or []][:30]
    issues = [{"kind": i.get("kind", "other"), "severity": i.get("severity", "low"), "detail": str(i.get("detail", ""))[:200]}
              for i in data.get("issues") or []][:10]
    violations = parse_violations(data.get("violations")) if rule_lines(camera) else []
    sure = [v for v in violations if v["confidence"] >= camera.alert_confidence]
    for v in violations:
        v["alert"] = v in sure
    actions = [] if is_test else _update_tables(camera, tables, membership)
    check = Check.objects.create(camera=camera, summary=str(data.get("summary", ""))[:400], people=data.get("people"),
                                 queue=data.get("queue"), tables=tables, issues=issues, violations=violations,
                                 actions=actions, by=membership, is_test=is_test,
                                 loop_position_sec=loop_position if is_test else None)
    if sure:  # the evidence: only frames that show a rule break are kept
        ext = {"image/png": "png", "image/webp": "webp"}.get(media_type, "jpg")
        check.frame.save(f"{check.id}.{ext}", ContentFile(image), save=False)
        Check.objects.filter(id=check.id).update(frame=check.frame.name)
    alerts = raise_alerts(camera, check, sure)
    camera.last_checked_at = timezone.now()
    camera.save(update_fields=["last_checked_at", "updated_at"])
    if not is_test and (actions or alerts or any(i["severity"] == "high" for i in issues)):
        record("cctv.check", entity=check, summary=f"{camera.name}: {check.summary}"[:200],
               after={"actions": actions, "issues": len(issues), "alerts": len(alerts)})
    return check


def raise_alerts(camera: Camera, check: Check, sure: list[dict]) -> list[Alert]:
    """One alert per rule broken in this frame, unless the same rule was raised on this camera in the last few
    minutes. A high one from a live camera also puts one to-do on the outlet's list (one per rule while it is open)."""
    since = timezone.now() - timedelta(minutes=camera.repeat_after_min)
    recent = set(Alert.objects.filter(camera=camera, created_at__gte=since).values_list("rule", flat=True))
    by_rule: dict[str, list[dict]] = {}
    for v in sorted(sure, key=lambda v: -v["confidence"]):
        by_rule.setdefault(v["rule"], []).append(v)
    out = []
    for rule, seen in by_rule.items():
        if rule in recent:
            continue
        top = seen[0]
        more = f" (and {len(seen) - 1} more)" if len(seen) > 1 else ""
        severity = max((v["severity"] for v in seen), key=["low", "medium", "high"].index)
        alert = Alert.objects.create(camera=camera, check_ref=check, rule=rule, person=top["person"][:160],
                                     detail=(top["detail"] + more)[:240], confidence=top["confidence"],
                                     severity=severity, box=top["box"], loop_position_sec=check.loop_position_sec,
                                     is_test=check.is_test)
        if not check.is_test and severity == "high":
            _todo(camera, alert)
        out.append(alert)
    return out


def _todo(camera: Camera, alert: Alert) -> None:
    from access.models import Role
    from tasks.models import Task

    if Alert.objects.filter(camera=camera, rule=alert.rule, task__status=Task.Status.OPEN).exclude(id=alert.id).exists():
        return
    now = timezone.now()
    role = Role.objects.filter(key="location_manager").first() or Role.objects.filter(key="owner").first()
    task = Task.objects.create(kind=Task.Kind.SYSTEM, location_id=camera.location_id, run_date=timezone.localdate(),
                               title=f"{camera.name}: {alert.get_rule_display().lower()}, {alert.person}"[:160],
                               note=f"Seen on camera at {timezone.localtime(now):%H:%M}: {alert.detail}",
                               due_at=now + timedelta(minutes=15), grace_minutes=0, priority="high",
                               assignee_role=role)
    Alert.objects.filter(id=alert.id).update(task=task)
    alert.task = task


def decide(alert: Alert, status: str, membership) -> Alert:
    """Acknowledge an alert or mark it a false alarm; its to-do closes with it."""
    from tasks.models import Task

    alert.status = status
    alert.decided_by = membership
    alert.decided_at = timezone.now()
    alert.save(update_fields=["status", "decided_by", "decided_at", "updated_at"])
    task = alert.task
    if task is not None and task.status == Task.Status.OPEN:
        task.status = Task.Status.DONE if status == Alert.Status.ACKNOWLEDGED else Task.Status.SKIPPED
        task.done_at = alert.decided_at
        task.done_by = membership if status == Alert.Status.ACKNOWLEDGED else None
        task.save(update_fields=["status", "done_at", "done_by", "updated_at"])
    if not alert.is_test:
        record("cctv.alert", entity=alert, summary=f"Camera alert {alert.get_status_display().lower()}: "
                                                   f"{alert.camera.name}, {alert.get_rule_display()}"[:200])
    return alert


def _update_tables(camera: Camera, seen: list[dict], membership) -> list[str]:
    """Move tables along the cleaning cycle when the camera clearly shows it (never skipping cleaning)."""
    from resources.models import Resource
    from resources.services import NORMAL, transition

    by_name = {r.name.lower(): r for r in Resource.objects.filter(location_id=camera.location_id, is_active=True)}
    done = []
    for t in seen:
        said = (t["name"] or "").strip().lower()
        r = by_name.get(said)
        if r is None:  # "round table by the window (Table 1)": the longest name the AI mentions
            hits = [n for n in by_name if re.search(rf"\b{re.escape(n)}\b", said)]
            r = by_name[max(hits, key=len)] if hits else None
        if r is None:
            continue
        to = {"needs_cleaning": Resource.Status.NEEDS_CLEANING, "clean_empty": Resource.Status.READY}.get(t["state"])
        if to and r.status != to and (r.status, to) in NORMAL:
            transition(r, to, membership, frozenset())
            done.append(f"{r.name}: {'needs cleaning' if to == Resource.Status.NEEDS_CLEANING else 'ready'} "
                        f"(seen on {camera.name})")
    return done


def visible(perms, qs=None):
    """Owner (sets cameras up): every camera. Managers: all but owner-only ones. The team: cameras meant for them."""
    qs = Camera.objects.all() if qs is None else qs
    if perms is None or "floor.cameras.manage" in perms:
        return qs
    if "floor.cameras.view" in perms:
        return qs.exclude(audience=Camera.Audience.OWNER)
    if "floor.cameras.team" in perms:
        return qs.filter(audience=Camera.Audience.TEAM)
    return qs.none()


def live_only(qs):
    """Real cameras: not marked test and with no test video."""
    return qs.filter(feed_kind=Camera.FeedKind.LIVE).filter(Q(test_video="") | Q(test_video__isnull=True))


def test_filter(qs, test: str = "exclude"):
    """Checks or alerts: exclude (real only, the default everywhere), include (both) or only (test only)."""
    if test == "only":
        return qs.filter(is_test=True)
    return qs if test == "include" else qs.filter(is_test=False)


def open_issues(location_ids=None, hours: int = 3, perms=None) -> list[dict]:
    """What Home, the daily report and the AI show: issues from each real camera's latest real check in the last
    few hours, and its open rule-break alerts. Never anything from a test feed."""
    since = timezone.now() - timedelta(hours=hours)
    cameras = live_only(visible(perms, Camera.objects.filter(is_active=True)))
    if location_ids is not None:
        cameras = cameras.filter(location_id__in=location_ids)
    out = []
    for cam in cameras:
        latest = cam.checks.filter(created_at__gte=since, is_test=False).first()
        if latest is not None:
            for i in latest.issues:
                out.append({**i, "camera": cam.name, "at": latest.created_at})
            if latest.queue and latest.queue >= 5:
                out.append({"kind": "queue", "severity": "medium", "detail": f"{latest.queue} people waiting",
                            "camera": cam.name, "at": latest.created_at})
        for a in cam.alerts.filter(created_at__gte=since, is_test=False, status=Alert.Status.OPEN)[:5]:
            out.append({"kind": "hygiene", "severity": a.severity, "camera": cam.name, "at": a.created_at,
                        "detail": f"{a.get_rule_display()}: {a.person}, {a.detail}"[:200]})
    return out


def alert_rows(alerts) -> list[dict]:
    return [{"id": str(a.id), "camera": a.camera.name, "rule": a.rule, "rule_label": a.get_rule_display(),
             "person": a.person, "detail": a.detail, "confidence": a.confidence, "severity": a.severity,
             "status": a.status, "is_test": a.is_test, "at": a.created_at} for a in alerts]


def alerts_today(cameras, test: str = "exclude") -> dict:
    """Today's rule-break alerts from these cameras: how many, by rule, still open, and the latest few."""
    qs = test_filter(Alert.objects.filter(camera__in=cameras, created_at__date=timezone.localdate()), test)
    by_rule = {r["rule"]: r["n"] for r in qs.values("rule").annotate(n=Count("id"))}
    return {"count": sum(by_rule.values()), "open": qs.filter(status=Alert.Status.OPEN).count(),
            "by_rule": {dict(Alert.Rule.choices)[k]: n for k, n in by_rule.items()},
            "latest": alert_rows(qs.select_related("camera")[:8])}


def overview(location_ids=None, perms=None, test: str = "exclude") -> dict:
    """Each camera's latest check, today's numbers, open issues and today's rule-break alerts.

    test: exclude (the default, and what the AI and Home use) leaves test feeds out entirely; include adds the test
    cameras' rows and their alerts, marked is_test; the day's numbers and open issues are always real cameras only.
    """
    cameras = visible(perms, Camera.objects.filter(is_active=True).select_related("location"))
    if location_ids is not None:
        cameras = cameras.filter(location_id__in=location_ids)
    real = live_only(cameras)
    rows = []
    for cam in cameras if test != "exclude" else real:
        is_test = cam.is_test
        if test == "only" and not is_test:
            continue
        latest = test_filter(cam.checks.all(), "include" if is_test else "exclude").first()
        rows.append({"id": str(cam.id), "audience": cam.audience, "camera": cam.name,
                     "location": cam.location.name, "area": cam.area, "is_test": is_test,
                     "last_checked_at": cam.last_checked_at,
                     "latest": {"summary": latest.summary, "people": latest.people, "queue": latest.queue,
                                "issues": latest.issues, "violations": latest.violations,
                                "actions": latest.actions, "at": latest.created_at, "is_test": latest.is_test}
                     if latest else None})
    today = timezone.localdate()
    checks_today = Check.objects.filter(created_at__date=today, camera__in=real, is_test=False)
    out = {"cameras": rows, "checks_today": checks_today.count(),
           "tables_updated_today": sum(len(c.actions) for c in checks_today),
           "open_issues": open_issues(location_ids, perms=perms),
           "alerts_today": alerts_today(real)}
    if test != "exclude":
        out["test_alerts_today"] = alerts_today(cameras, "only")
    return out


# ---- what checking costs ----------------------------------------------------------------------------------------

TYPICAL_CHECK = {"input_tokens": 1800, "output_tokens": 400}  # one frame and the prompt; the tool call back


def cost_per_check() -> dict:
    """Credits one check uses: the average of this business's last 20 camera checks, else a typical check."""
    from metering import credits
    from metering.models import CostEvent

    recent = [q for q in CostEvent.objects.filter(feature="ai.vision").order_by("-created_at")
              .values_list("quantities", flat=True)[:20] if isinstance(q, dict)]
    if recent:
        qty = {k: sum(float(q.get(k) or 0) for q in recent) / len(recent) for k in TYPICAL_CHECK}
        basis = "recent"
    else:
        qty, basis = dict(TYPICAL_CHECK), "typical"
    milli = credits.credits_for("ai.vision", qty)
    return {"credits_per_check": str(credits.to_credits(milli)), "value_paise_per_check": credits.value_paise(milli),
            "milli_per_check": milli, "basis": basis}


def per_hour(milli_per_check: int, every_sec: int) -> dict:
    from metering import credits

    milli = round(milli_per_check * 3600 / max(1, every_sec))
    return {"credits": str(credits.to_credits(milli)), "value_paise": credits.value_paise(milli)}


# ---- evidence retention -----------------------------------------------------------------------------------------

def cleanup_evidence(now=None) -> int:
    """Delete alert screenshots older than each camera's retention (7 days live, 1 day test unless set). The alerts
    stay, without their picture. Returns how many frames went."""
    now = now or timezone.now()
    gone = 0
    for cam in Camera.objects.all():
        live_days, test_days = cam.keep_evidence_days or 7, cam.keep_evidence_days or 1
        old = Check.objects.filter(camera=cam).exclude(frame="").filter(
            Q(is_test=False, created_at__lt=now - timedelta(days=live_days))
            | Q(is_test=True, created_at__lt=now - timedelta(days=test_days)))
        for check in old:
            check.frame.delete(save=False)
            Check.objects.filter(id=check.id).update(frame="")
            gone += 1
    return gone
