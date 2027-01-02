"""Access-request operations on the database. Each public function is one transaction."""

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import AccessRequest, User, UserRole
from app.domain.access import (
    FULFILLED,
    OPEN_STATUSES,
    PENDING_IT,
    PENDING_MANAGER,
    REJECTED,
    AccessRuleError,
    clean_text,
)


@dataclass(frozen=True)
class CreateResult:
    request: AccessRequest
    created: bool


def plan(session: Session, user: User, *, resource: str, justification: str) -> User:
    """Refuse a request that cannot be submitted; return the manager who would decide it."""
    resource, _ = clean_text(resource, justification)
    manager = session.get(User, user.manager_id) if user.manager_id else None
    is_manager = (
        session.get(UserRole, (manager.id, "manager")) is not None if manager is not None else False
    )
    if manager is None or not manager.is_active or not is_manager or manager.id == user.id:
        raise AccessRuleError("no_approver", "You have no manager set who could approve this.")
    duplicate = session.scalar(
        select(AccessRequest.id).where(
            AccessRequest.user_id == user.id,
            func.lower(AccessRequest.resource) == resource.lower(),
            AccessRequest.status.in_(OPEN_STATUSES),
        )
    )
    if duplicate:
        raise AccessRuleError(
            "duplicate_request", "You already have an open request for this access.", 409
        )
    return manager


def create(
    session: Session, user: User, *, resource: str, justification: str, idempotency_key: str
) -> CreateResult:
    """Submit a request. Repeating the same call with the same key changes nothing."""
    resource, justification = clean_text(resource, justification)
    # Locking the employee's row makes concurrent submissions take turns.
    session.execute(select(User.id).where(User.id == user.id).with_for_update())
    existing = session.scalar(
        select(AccessRequest).where(
            AccessRequest.user_id == user.id, AccessRequest.idempotency_key == idempotency_key
        )
    )
    if existing:
        if (existing.resource, existing.justification) != (resource, justification):
            raise AccessRuleError(
                "idempotency_key_reused",
                "That Idempotency-Key was already used for a different request.",
                409,
            )
        return CreateResult(existing, False)
    plan(session, user, resource=resource, justification=justification)
    request = AccessRequest(
        user_id=user.id,
        resource=resource,
        justification=justification,
        status=PENDING_MANAGER,
        idempotency_key=idempotency_key,
    )
    session.add(request)
    session.flush()
    _record(session, "access.request", request, user)
    session.commit()
    return CreateResult(request, True)


def get_request(
    session: Session, request_id: uuid.UUID, *, lock: bool = False
) -> AccessRequest | None:
    query = select(AccessRequest).where(AccessRequest.id == request_id)
    return session.scalar(query.with_for_update() if lock else query)


def decide(session: Session, request: AccessRequest, manager: User, *, approve: bool):
    """The manager's step. The caller has already checked permission."""
    _expect(request, PENDING_MANAGER)
    if approve:
        request.status, request.approved_by = PENDING_IT, manager.id
    else:
        request.status = REJECTED
    _record(session, "access.approve" if approve else "access.reject", request, manager)
    session.commit()
    return request


def fulfil(session: Session, request: AccessRequest, agent: User, *, grant: bool):
    """IT's step, after the manager approved. The caller has already checked permission."""
    _expect(request, PENDING_IT)
    if grant:
        request.status, request.fulfilled_by = FULFILLED, agent.id
    else:
        request.status = REJECTED
    _record(session, "access.fulfil" if grant else "access.decline", request, agent)
    session.commit()
    return request


def _expect(request: AccessRequest, status: str) -> None:
    if request.status != status:
        raise AccessRuleError("not_pending", f"This request is {request.status}.", 409)


def _record(session: Session, action: str, request: AccessRequest, actor: User) -> None:
    audit.record(
        action=action,
        outcome=audit.SUCCESS,
        target_type="access_request",
        target_id=str(request.id),
        actor_id=actor.id,
        session=session,
    )
