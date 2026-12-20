"""The role-permission rules. Pure Python: no web or database code.

MATRIX mirrors docs/permission-matrix.md, and a test keeps the two identical.
A permission or role that is not listed is denied.
"""

from collections.abc import Iterable
from enum import IntEnum
from uuid import UUID


class Scope(IntEnum):
    OWN = 1
    TEAM = 2
    ALL = 3


ROLES = ("employee", "manager", "hr_staff", "it_support", "system_admin")
OWN, TEAM, ALL = Scope.OWN, Scope.TEAM, Scope.ALL

MATRIX: dict[str, dict[str, Scope]] = {
    "policy:read": dict.fromkeys(ROLES, ALL),
    "hr_doc:read": {"hr_staff": ALL},
    "it_doc:read": {"it_support": ALL},
    "hr_doc:manage": {"hr_staff": ALL},
    "it_doc:manage": {"it_support": ALL},
    "profile:read": {"employee": OWN, "manager": TEAM, "hr_staff": ALL, "system_admin": ALL},
    "leave_balance:read": {"employee": OWN, "manager": TEAM, "hr_staff": ALL},
    "leave:create": {"employee": OWN},
    "leave:read": {"employee": OWN, "manager": TEAM, "hr_staff": ALL},
    "leave:approve": {"manager": TEAM},
    "ticket:create": {"employee": OWN},
    "ticket:read": {"employee": OWN, "it_support": ALL},
    "ticket:update": {"it_support": ALL},
    "access:request": {"employee": OWN},
    "access:approve": {"manager": TEAM},
    "access:fulfil": {"it_support": ALL},
    "user:manage": {"system_admin": ALL},
    "audit:read": {"system_admin": ALL},
}

# Nobody decides on their own request (rule 3).
SELF_DECISION_FORBIDDEN = frozenset({"leave:approve", "access:approve", "access:fulfil"})


def scope_for(roles: Iterable[str], permission: str) -> Scope | None:
    """The widest scope any of the roles grants, or None if denied."""
    granted = MATRIX.get(permission, {})
    return max((granted[role] for role in roles if role in granted), default=None)


def effective_permissions(roles: Iterable[str]) -> dict[str, Scope]:
    roles = tuple(roles)
    result = {}
    for permission in MATRIX:
        scope = scope_for(roles, permission)
        if scope is not None:
            result[permission] = scope
    return result


def can_act_on(
    permission: str,
    scope: Scope | None,
    *,
    actor_id: UUID,
    target_user_id: UUID,
    target_manager_id: UUID | None = None,
) -> bool:
    """Whether the actor may use this permission on a record owned by target_user_id."""
    if scope is None:
        return False
    is_self = target_user_id == actor_id
    if is_self and permission in SELF_DECISION_FORBIDDEN:
        return False
    if scope is Scope.ALL or is_self:
        return True
    return scope is Scope.TEAM and target_manager_id == actor_id
