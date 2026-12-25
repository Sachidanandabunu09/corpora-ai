"""Account management. Permission is checked by the caller."""

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import LeaveBalance, User, UserRole
from app.core import clock
from app.core.security import hash_password
from app.domain.leave import DEFAULT_ENTITLEMENT
from app.domain.permissions import ROLES

MIN_PASSWORD_LENGTH = 12


class UserRuleError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _clean_roles(roles: list[str]) -> set[str]:
    unknown = set(roles) - set(ROLES)
    if unknown:
        raise UserRuleError("invalid_role", f"Unknown role: {', '.join(sorted(unknown))}.")
    return {"employee", *roles}


def _check_manager(session: Session, user_id: uuid.UUID | None, manager_id: uuid.UUID) -> None:
    """The manager must hold the manager role, and reporting lines must not loop."""
    manager = session.get(User, manager_id)
    is_manager = session.get(UserRole, (manager_id, "manager"))
    if manager is None or not manager.is_active or is_manager is None:
        raise UserRuleError("invalid_manager", "The manager must be an active user with that role.")
    seen: set[uuid.UUID] = set()
    while manager is not None and manager.id not in seen:
        if manager.id == user_id:
            raise UserRuleError("invalid_manager", "That would make the reporting line loop.")
        seen.add(manager.id)
        manager = session.get(User, manager.manager_id) if manager.manager_id else None


def create_user(
    session: Session,
    *,
    email: str,
    full_name: str,
    department: str,
    password: str,
    roles: list[str],
    manager_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
) -> User:
    email, full_name = email.strip().lower(), full_name.strip()
    if "@" not in email or not full_name:
        raise UserRuleError("invalid_user", "A valid email and a full name are required.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise UserRuleError(
            "weak_password", f"The password must be at least {MIN_PASSWORD_LENGTH} characters."
        )
    wanted = _clean_roles(roles)
    if session.scalar(select(User.id).where(User.email == email)):
        raise UserRuleError("email_taken", "An account with that email already exists.", 409)
    if manager_id:
        _check_manager(session, None, manager_id)
    user = User(
        email=email,
        full_name=full_name,
        department=department.strip(),
        password_hash=hash_password(password),
        manager_id=manager_id,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise UserRuleError(
            "email_taken", "An account with that email already exists.", 409
        ) from None
    session.add_all(UserRole(user_id=user.id, role=role) for role in wanted)
    year = clock.today().year
    session.add_all(
        LeaveBalance(user_id=user.id, leave_type=kind, year=year, total_days=days, used_days=0)
        for kind, days in DEFAULT_ENTITLEMENT.items()
    )
    audit.record(
        action="user.create",
        outcome=audit.SUCCESS,
        target_type="user",
        target_id=str(user.id),
        actor_id=actor_id,
        details={"roles": sorted(wanted)},
        session=session,
    )
    session.commit()
    return user


def update_user(session: Session, user: User, changes: dict[str, Any], actor_id: uuid.UUID) -> User:
    """Change name, department, manager, roles or active status."""
    if user.id == actor_id and ("roles" in changes or changes.get("is_active") is False):
        raise UserRuleError(
            "own_account", "You cannot change your own roles or deactivate yourself.", 403
        )
    details: dict[str, Any] = {}
    for name in ("full_name", "department", "designation"):
        if changes.get(name):
            setattr(user, name, changes[name].strip())
            details[name] = "changed"
    if "manager_id" in changes:
        if changes["manager_id"]:
            _check_manager(session, user.id, changes["manager_id"])
        user.manager_id = changes["manager_id"]
        details["manager_id"] = str(user.manager_id) if user.manager_id else None
    if changes.get("is_active") is not None:
        user.is_active = details["is_active"] = changes["is_active"]
    if changes.get("roles") is not None:
        wanted = _clean_roles(changes["roles"])
        session.execute(delete(UserRole).where(UserRole.user_id == user.id))
        session.add_all(UserRole(user_id=user.id, role=role) for role in wanted)
        details["roles"] = sorted(wanted)
    audit.record(
        action="user.update",
        outcome=audit.SUCCESS,
        target_type="user",
        target_id=str(user.id),
        actor_id=actor_id,
        details=details,
        session=session,
    )
    session.commit()
    return user
