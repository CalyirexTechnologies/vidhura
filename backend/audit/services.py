import json

from django.core.serializers.json import DjangoJSONEncoder

from core.context import current_membership_id, current_user_id, request_meta


def _jsonable(value):
    return None if value is None else json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def record(action: str, *, entity=None, summary: str = "", before=None, after=None, reason: str = ""):
    """Write one audit entry for the active tenant. Never pass secrets (PINs, tokens) in before/after."""
    from accounts.models import User

    from .models import AuditLog

    user_id = current_user_id()
    actor = User.objects.filter(id=user_id).first() if user_id else None
    meta = request_meta()
    return AuditLog.objects.create(
        actor_user=actor,
        actor_label=(actor.name or actor.phone) if actor else "system",
        membership_id=current_membership_id(),
        action=action,
        entity_type=entity._meta.label_lower if entity is not None else "",
        entity_id=str(entity.pk) if entity is not None else "",
        summary=summary[:300],
        before=_jsonable(before),
        after=_jsonable(after),
        reason=reason,
        ip=meta.ip if meta else None,
        user_agent=meta.user_agent if meta else "",
        request_id=meta.request_id if meta else "",
        device_id=meta.device_id if meta else None,
    )
