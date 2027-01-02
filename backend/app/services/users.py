"""Account management. Permission is checked by the caller."""

import re
import uuid
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import Department, Document, LeaveBalance, User, UserRole
from app.core import clock
from app.core.security import hash_password
from app.domain.leave import DEFAULT_ENTITLEMENT
from app.domain.permissions import ROLES

MIN_PASSWORD_LENGTH = 12
_DEPARTMENT_NAME = re.compile(r"^[a-z][a-z0-9 -]{1,58}$")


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


def _clean_department_name(name: str) -> str:
    cleaned = " ".join(name.strip().lower().split())
    if not _DEPARTMENT_NAME.fullmatch(cleaned):
        raise UserRuleError(
            "invalid_department",
            "A department name must be 2-59 lowercase letters, numbers, spaces or hyphens.",
        )
    return cleaned


def _existing_department(session: Session, name: str) -> Department:
    cleaned = _clean_department_name(name)
    department = session.scalar(select(Department).where(Department.name == cleaned))
    if department is None:
        raise UserRuleError(
            "invalid_department", "Choose a department that exists in the department list."
        )
    return department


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


def _direct_report_count(session: Session, user_id: uuid.UUID) -> int:
    return int(
        session.scalar(select(func.count()).select_from(User).where(User.manager_id == user_id))
        or 0
    )


def _active_admin_count(session: Session, *, excluding: uuid.UUID | None = None) -> int:
    query = (
        select(func.count(func.distinct(User.id)))
        .select_from(User)
        .join(UserRole, UserRole.user_id == User.id)
        .where(User.is_active.is_(True), UserRole.role == "system_admin")
    )
    if excluding is not None:
        query = query.where(User.id != excluding)
    return int(session.scalar(query) or 0)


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
    _existing_department(session, department)
    if session.scalar(select(User.id).where(User.email == email)):
        raise UserRuleError("email_taken", "An account with that email already exists.", 409)
    if manager_id:
        _check_manager(session, None, manager_id)
    user = User(
        email=email,
        full_name=full_name,
        department=_clean_department_name(department),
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

    current_roles = set(session.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
    wanted_roles = _clean_roles(changes["roles"]) if changes.get("roles") is not None else None
    next_active = changes.get("is_active")
    if next_active is None:
        next_active = user.is_active
    loses_admin = "system_admin" in current_roles and (
        wanted_roles is not None and "system_admin" not in wanted_roles or not next_active
    )
    if loses_admin and _active_admin_count(session, excluding=user.id) == 0:
        raise UserRuleError(
            "last_admin", "At least one active system administrator must remain.", 409
        )

    loses_manager = "manager" in current_roles and (
        wanted_roles is not None and "manager" not in wanted_roles
    )
    if (loses_manager or (user.is_active and not next_active)) and _direct_report_count(
        session, user.id
    ):
        raise UserRuleError(
            "manager_has_reports",
            "Reassign this person's direct reports before removing the manager role or "
            "deactivating the account.",
            409,
        )

    details: dict[str, Any] = {}
    for name in ("full_name", "department", "designation"):
        if name not in changes:
            continue
        value = changes[name]
        if value is None:
            if name == "designation":
                user.designation = None
                details[name] = None
            continue
        cleaned = value.strip()
        if name == "department":
            _existing_department(session, cleaned)
            cleaned = _clean_department_name(cleaned)
        if cleaned:
            setattr(user, name, cleaned)
            details[name] = "changed" if name != "designation" else cleaned
    if "manager_id" in changes:
        if changes["manager_id"]:
            _check_manager(session, user.id, changes["manager_id"])
        user.manager_id = changes["manager_id"]
        details["manager_id"] = str(user.manager_id) if user.manager_id else None
    if "is_active" in changes and changes["is_active"] is not None:
        user.is_active = details["is_active"] = changes["is_active"]
    if wanted_roles is not None:
        session.execute(delete(UserRole).where(UserRole.user_id == user.id))
        session.add_all(UserRole(user_id=user.id, role=role) for role in wanted_roles)
        details["roles"] = sorted(wanted_roles)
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


def create_department(session: Session, name: str, actor_id: uuid.UUID) -> Department:
    cleaned = _clean_department_name(name)
    if session.scalar(select(Department.id).where(Department.name == cleaned)):
        raise UserRuleError("department_exists", "That department already exists.", 409)
    department = Department(name=cleaned)
    session.add(department)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise UserRuleError("department_exists", "That department already exists.", 409) from None
    audit.record(
        action="department.create",
        outcome=audit.SUCCESS,
        target_type="department",
        target_id=str(department.id),
        actor_id=actor_id,
        details={"name": cleaned},
        session=session,
    )
    session.commit()
    return department


def rename_department(
    session: Session, department: Department, new_name: str, actor_id: uuid.UUID
) -> Department:
    cleaned = _clean_department_name(new_name)
    if cleaned == department.name:
        return department
    if session.scalar(select(Department.id).where(Department.name == cleaned)):
        raise UserRuleError("department_exists", "That department already exists.", 409)
    old_name = department.name
    session.execute(update(User).where(User.department == old_name).values(department=cleaned))
    session.execute(
        update(Document).where(Document.department == old_name).values(department=cleaned)
    )
    department.name = cleaned
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise UserRuleError("department_exists", "That department already exists.", 409) from None
    audit.record(
        action="department.update",
        outcome=audit.SUCCESS,
        target_type="department",
        target_id=str(department.id),
        actor_id=actor_id,
        details={"renamed_to": cleaned},
        session=session,
    )
    session.commit()
    return department


def delete_department(session: Session, department: Department, actor_id: uuid.UUID) -> None:
    in_use = session.scalar(select(User.id).where(User.department == department.name).limit(1))
    in_documents = session.scalar(
        select(Document.id).where(Document.department == department.name).limit(1)
    )
    if in_use or in_documents:
        raise UserRuleError(
            "department_in_use",
            "Move users and documents out of this department before deleting it.",
            409,
        )
    name = department.name
    session.delete(department)
    audit.record(
        action="department.delete",
        outcome=audit.SUCCESS,
        target_type="department",
        target_id=str(department.id),
        actor_id=actor_id,
        details={"name": name},
        session=session,
    )
    session.commit()
