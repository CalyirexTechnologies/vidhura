"""Request-scoped tenant context (spec §4.2).

Two layers read it:
1. App layer: TenantModel's default manager filters every query by current_tenant_id().
2. Database layer: the same values are written into the current Postgres transaction with
   set_config(..., is_local => true). Row-level security policies read them through the
   SQL functions app_tenant() and app_user() (see core/rls.py).

Because the settings are transaction-local and every request is one transaction
(ATOMIC_REQUESTS), a tenant can never leak into the next request on the same connection.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from django.db import connection, transaction

_tenant: ContextVar[str | None] = ContextVar("tenant_id", default=None)
_user: ContextVar[str | None] = ContextVar("user_id", default=None)
_membership: ContextVar[str | None] = ContextVar("membership_id", default=None)
_meta: ContextVar[RequestMeta | None] = ContextVar("request_meta", default=None)


class TenantContextMissing(RuntimeError):
    """A tenant-owned table was used with no active tenant. We fail closed instead of guessing."""


class CrossTenantWrite(RuntimeError):
    """Code tried to save a row for a tenant other than the active one."""


@dataclass
class RequestMeta:
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    ip: str | None = None
    user_agent: str = ""
    device_id: str | None = None


def current_tenant_id() -> str | None:
    return _tenant.get()


def current_user_id() -> str | None:
    return _user.get()


def current_membership_id() -> str | None:
    return _membership.get()


def request_meta() -> RequestMeta | None:
    return _meta.get()


def set_request_meta(meta: RequestMeta | None) -> None:
    _meta.set(meta)


def _sync_db() -> None:
    """Copy the context into the current DB transaction. Outside a transaction there is nothing to scope."""
    if not connection.in_atomic_block:
        return
    with connection.cursor() as cur:
        cur.execute(
            "SELECT set_config('app.tenant_id', %s, true), set_config('app.user_id', %s, true)",
            [_tenant.get() or "", _user.get() or ""],
        )


def _s(value) -> str | None:
    return str(value) if value else None


def activate(tenant_id=None, user_id=None, membership_id=None) -> None:
    """Set the context for the rest of the current request. Must run inside a transaction."""
    if not connection.in_atomic_block:
        raise RuntimeError("activate() must run inside a transaction (requests use ATOMIC_REQUESTS)")
    _tenant.set(_s(tenant_id))
    _user.set(_s(user_id))
    _membership.set(_s(membership_id))
    _sync_db()


def clear() -> None:
    """Forget everything. Called by middleware at the end of every request."""
    _tenant.set(None)
    _user.set(None)
    _membership.set(None)
    _meta.set(None)
    _sync_db()


@contextmanager
def tenant_context(tenant_id=None, user_id=None, membership_id=None) -> Iterator[None]:
    """Run a block as a tenant (background jobs, management commands, provisioning, tests).

    Nesting is safe: on exit the outer values are restored in both the contextvars and the DB.
    """
    tokens = (_tenant.set(_s(tenant_id)), _user.set(_s(user_id)), _membership.set(_s(membership_id)))
    try:
        with transaction.atomic():
            _sync_db()
            yield
    finally:
        _tenant.reset(tokens[0])
        _user.reset(tokens[1])
        _membership.reset(tokens[2])
        _sync_db()


def user_context(user_id) -> contextmanager:
    """Signed-in user with no business selected (e.g. listing which businesses they belong to)."""
    return tenant_context(None, user_id)
