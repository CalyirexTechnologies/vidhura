"""Roles as modules: instead of ~100 permissions, each role is a grid of modules with a level each.

  Off     nothing in that module
  View    can look (lists, reports, their own records)
  Use     the everyday work (bill, mark tables, clock in, record wastage, ask for leave)
  Manage  everything, including approvals, settings, overrides and money-sensitive views

The fine permissions are still there underneath ("Advanced"); a role whose permissions don't match a level exactly
shows that module as "custom".
"""

from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record

from .catalog import CATALOG
from .policy import expand

LEVELS = ["off", "view", "use", "manage"]
MANAGE_WORDS = ("manage", "approve", "override", "setup", "write", "transfer", "export", "above_cap", "adjust",
                "send", "spend", "design", "configure")


# Everyday counter work even though the words say otherwise.
EVERYDAY = {"sales.drawer.manage", "customers.records.manage", "floor.cameras.team"}


def _kind(code: str) -> str:
    action = code.split(".", 2)[-1]
    perm = CATALOG[code]
    if code in EVERYDAY or action.endswith("_own"):
        return "use"  # their own records, and the counter's daily work
    if action.startswith("view") or action in ("see",):
        return "manage" if perm.sensitive and not action.endswith("_own") else "view"
    if perm.sensitive or any(w in action for w in MANAGE_WORDS):
        return "manage"
    return "use"


def level_sets(module: str) -> dict[str, frozenset]:
    codes = [c for c in CATALOG if c.split(".", 1)[0] == module]
    view = frozenset(c for c in codes if _kind(c) == "view")
    use = view | frozenset(c for c in codes if _kind(c) == "use")
    return {"off": frozenset(), "view": view, "use": use, "manage": frozenset(codes)}


def level_of(perms: frozenset, module: str) -> tuple[str, bool]:
    """(the highest kind of thing the role can do in the module, whether it matches that level exactly)."""
    sets = level_sets(module)
    held = perms & sets["manage"]
    if not held:
        return "off", True
    kinds = {_kind(c) for c in held}
    lvl = "manage" if "manage" in kinds else "use" if "use" in kinds else "view"
    return lvl, held == sets[lvl]


def grid(roles, enabled: set[str], vocab: dict | None = None) -> dict:
    from tenancy.modules import MODULES

    modules = []
    for key, m in MODULES.items():
        if key not in enabled or not m.available:
            continue
        sets = level_sets(key)
        if not sets["manage"]:
            continue
        modules.append({"key": key, "label": m.label.format(**(vocab or {})) if vocab else m.label,
                        "description": m.description.format(**(vocab or {})) if vocab else m.description,
                        "levels": {lvl: sorted(CATALOG[c].label for c in sets[lvl] - (sets[LEVELS[i - 1]] if i else frozenset()))
                                   for i, lvl in enumerate(LEVELS) if lvl != "off"}})
    rows = []
    for role in roles:
        if not role.assignable and role.key != "owner":
            continue  # the AI's own role and other system-only roles
        perms = expand(role.permissions)
        cells = {}
        for m in modules:
            lvl, exact = level_of(perms, m["key"])
            cells[m["key"]] = {"level": lvl, "custom": not exact}
        rows.append({"id": str(role.id), "key": role.key, "name": role.name, "description": role.description,
                     "rank": role.rank, "is_system": role.is_system, "editable": role.key != "owner",
                     "members": getattr(role, "member_count", None), "modules": cells})
    return {"modules": modules, "roles": rows}


def set_levels(role, levels: dict[str, str], actor) -> None:
    """Change a role's modules. Modules not named keep their permissions as they are."""
    if role.key == "owner":
        raise ValidationError({"detail": "The owner always has everything."})
    actor_perms = expand(actor.role.permissions)
    perms = set(expand(role.permissions))
    before = sorted(role.permissions)
    for module, lvl in levels.items():
        if lvl not in LEVELS:
            raise ValidationError({"levels": f"{module}: pick off, view, use or manage."})
        sets = level_sets(module)
        if not sets["manage"]:
            raise ValidationError({"levels": f"Unknown module {module}."})
        perms -= sets["manage"]
        perms |= sets[lvl]
    if actor.role.key != "owner" and not frozenset(perms) <= actor_perms:
        raise PermissionDenied("You can only give what your own role has.")
    if actor.role.key != "owner" and role.rank < actor.role.rank:
        raise PermissionDenied("You cannot change a role above your own.")
    role.permissions = sorted(perms)
    role.save(update_fields=["permissions", "updated_at"])
    record("role.changed", entity=role, summary=f"{role.name}: " + ", ".join(f"{m} {lvl}" for m, lvl in levels.items()),
           before={"permissions": before}, after={"permissions": role.permissions})
