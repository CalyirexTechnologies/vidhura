"""The view layer of tenancy + RBAC. Every API view in the product uses AppViewMixin.

Order for each request (after authentication):
  1. PIN sessions may only reach views marked pin_allowed (spec §5).
  2. Tenant from the X-Tenant-Id header (or the PIN token); the person must be an active member.
  3. The tenant is activated in the app layer and the DB transaction (core.context).
  4. RequiresPerm checks the permission this view/action needs (spec §6.1).
"""

import uuid

from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS, BasePermission

from core.context import activate

DENY = "__deny__"


class RequiresPerm(BasePermission):
    message = "Your role does not allow this."

    def has_permission(self, request, view) -> bool:
        code = view.required_perm(request)
        if code is None:
            return True
        perms = getattr(request, "perms", frozenset())
        if isinstance(code, tuple):  # any one of these is enough, e.g. ("x.view", "x.view_own")
            return any(c in perms for c in code)
        return code in perms


class AppViewMixin:
    tenant_required: bool = True
    pin_allowed: bool = False
    # {"read": code, "write": code, "<action>": code}. None means "any active member".
    # A view that forgets to declare a permission is denied (fail closed).
    perms: dict | None = {}

    def dispatch(self, request, *args, **kwargs):
        from metering.credits import audit_batch

        # Credits this request uses go into the audit log once, as one line per feature (metering/credits.py).
        with audit_batch():
            return super().dispatch(request, *args, **kwargs)

    def get_permissions(self):
        permissions = super().get_permissions()
        if self.tenant_required:
            permissions.append(RequiresPerm())
        return permissions

    def check_permissions(self, request):
        user = request.user
        if user is not None and user.is_authenticated:
            self._resolve_context(request)
        super().check_permissions(request)

    def required_perm(self, request):
        if self.perms is None:
            return None
        action = getattr(self, "action", None)
        if action and action in self.perms:
            return self.perms[action]
        return self.perms.get("read" if request.method in SAFE_METHODS else "write", DENY)

    def _resolve_context(self, request) -> None:
        from tenancy.models import Membership
        from tenancy.services import enabled_modules

        from .policy import effective_permissions

        token = request.auth
        scope = token.get("scope", "user") if token is not None else "user"
        request.session_scope = scope
        if scope == "pin" and not self.pin_allowed:
            raise PermissionDenied("A PIN session can only use front-line screens. Sign in with OTP for this.")

        if not self.tenant_required:
            activate(None, request.user.id)
            request.membership = request.tenant = None
            request.perms = frozenset()
            return

        raw = request.headers.get("X-Tenant-Id", "")
        if scope == "pin":
            if raw and raw != token.get("tid"):
                raise PermissionDenied("This PIN session belongs to another business.")
            raw = token.get("tid", "")
        try:
            tenant_id = uuid.UUID(str(raw))
        except ValueError:
            raise ValidationError({"detail": "Choose a business first (X-Tenant-Id header)."}) from None

        activate(None, request.user.id)  # lets RLS show this person's own memberships
        membership = (
            Membership.all_objects.select_related("role", "tenant")
            .filter(tenant_id=tenant_id, user_id=request.user.id, status=Membership.Status.ACTIVE)
            .first()
        )
        if membership is None or membership.tenant.status != "active":
            raise NotFound("Business not found.")  # never reveal whether another business exists
        if scope == "pin" and str(membership.id) != token.get("mid"):
            raise PermissionDenied("This PIN session belongs to someone else.")

        activate(tenant_id, request.user.id, membership.id)
        request.membership = membership
        request.tenant = membership.tenant
        request.perms = effective_permissions(membership.role.permissions, enabled_modules())
        request.allowed_location_ids = None if membership.all_locations else set(membership.location_ids())


def location_in_scope(request, location_id) -> bool:
    allowed = getattr(request, "allowed_location_ids", None)
    return allowed is None or location_id in allowed


def scope_to_locations(request, queryset, field: str = "location_id"):
    allowed = getattr(request, "allowed_location_ids", None)
    if allowed is None:
        return queryset
    return queryset.filter(**{f"{field}__in": allowed})


# What people (and the voice) say for the outlet they're working in.
THIS_OUTLET = {"this", "current", "here", "this outlet", "current outlet", "my outlet", "this branch", "this shop"}


def query_location(request, param: str = "location") -> str | None:
    """?location= as a checked outlet id, or None when it isn't given (or is "all").

    "this" / "current" is the caller's outlet when they work at only one (or the business has one). Anything that isn't
    an outlet id is a plain 400 in words, never a server error. (Callers still scope to the person's own outlets.)"""
    raw = str(request.query_params.get(param) or "").strip()
    if not raw or raw.lower() in ("all", "any", "every", "everywhere"):
        return None
    if raw.lower() in THIS_OUTLET:
        from tenancy.models import Location

        ids = list(scope_to_locations(request, Location.objects.filter(is_active=True), field="id")
                   .values_list("id", flat=True)[:2])
        if len(ids) == 1:
            return str(ids[0])
        raise ValidationError({param: "Which outlet? Give the outlet's id (from the list of outlets)."})
    try:
        loc = uuid.UUID(raw)
    except ValueError:
        raise ValidationError({param: f"'{raw[:40]}' isn't an outlet. Give the outlet's id (from the list of outlets)."}) from None
    return str(loc)
