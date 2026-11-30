"""Permission evaluation (spec §6.1):

    allowed = plan/tenant has the module on
            ∧ role grants the permission
            ∧ location is within the member's scope
            ∧ (own-only variants match the owner)
"""

from fnmatch import fnmatchcase

from .catalog import CATALOG


def module_of(code: str) -> str:
    return code.split(".", 1)[0]


def expand(patterns) -> frozenset[str]:
    """Turn role patterns ('sales.*', '!marketing.ads.spend') into concrete permission codes."""
    allow: set[str] = set()
    deny: set[str] = set()
    for pattern in patterns:
        negate = pattern.startswith("!")
        pat = pattern[1:] if negate else pattern
        matched = {code for code in CATALOG if fnmatchcase(code, pat)}
        (deny if negate else allow).update(matched)
    return frozenset(allow - deny)


def effective_permissions(role_patterns, enabled_modules) -> frozenset[str]:
    return frozenset(c for c in expand(role_patterns) if module_of(c) in enabled_modules)


def allows(perms, code: str, *, own: bool = False) -> bool:
    """`own=True` when the record belongs to the member: then the `_own` variant also counts."""
    return code in perms or (own and f"{code}_own" in perms)
