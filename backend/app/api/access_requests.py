"""Access requests (employee, then manager, then IT) and the approval inbox."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import AccessRequest, LeaveRequest, User
from app.adapters.db.scoping import visible_user_filter
from app.api.access import Access, require_permission
from app.api.deps import CurrentUserDep, SessionDep
from app.core.errors import ApiError
from app.domain.access import PENDING_IT, PENDING_MANAGER, STATUSES, AccessRuleError
from app.domain.permissions import Scope, scope_for
from app.services import access as service

router = APIRouter()
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]


class CreateBody(BaseModel):
    resource: str = Field(min_length=2, max_length=120)
    justification: str = Field(min_length=5, max_length=1000)


class DecisionBody(BaseModel):
    decision: Literal["approve", "reject"]


class FulfilBody(BaseModel):
    decision: Literal["fulfil", "reject"] = "fulfil"


class AccessRequestOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    requester: str
    resource: str
    justification: str
    status: str
    approved_by: uuid.UUID | None
    fulfilled_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    approver: str | None = None
    fulfiller: str | None = None


class InboxLeaveOut(BaseModel):
    id: uuid.UUID
    requester: str
    leave_type: str
    start_date: str
    end_date: str
    days: int
    reason: str | None


class Inbox(BaseModel):
    leave_to_approve: list[InboxLeaveOut]
    access_to_approve: list[AccessRequestOut]
    access_to_fulfil: list[AccessRequestOut]


def _name(session: Session, user_id: uuid.UUID | None) -> str | None:
    user = session.get(User, user_id) if user_id else None
    return user.full_name if user else None


def _out(session: Session, request: AccessRequest) -> AccessRequestOut:
    return AccessRequestOut(
        id=request.id,
        user_id=request.user_id,
        requester=session.get(User, request.user_id).full_name,
        resource=request.resource,
        justification=request.justification,
        status=request.status,
        approved_by=request.approved_by,
        fulfilled_by=request.fulfilled_by,
        created_at=request.created_at,
        updated_at=request.updated_at,
        approver=_name(session, request.approved_by),
        fulfiller=_name(session, request.fulfilled_by),
    )


def _error(error: AccessRuleError) -> ApiError:
    return ApiError(error.status_code, error.code, error.message)


def _denied(access: Access, request_id: uuid.UUID, status: int, message: str) -> ApiError:
    audit.record(
        action=access.permission,
        outcome=audit.DENIED,
        target_type="access_request",
        target_id=str(request_id),
        actor_id=access.current.user.id,
    )
    return ApiError(status, "forbidden" if status == 403 else "not_found", message)


@router.post("/access-requests", status_code=201)
def create_access_request(
    body: CreateBody,
    response: Response,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("access:request"))],
    idempotency_key: Key,
) -> AccessRequestOut:
    try:
        result = service.create(
            session,
            access.current.user,
            resource=body.resource,
            justification=body.justification,
            idempotency_key=idempotency_key,
        )
    except AccessRuleError as error:
        raise _error(error) from None
    if not result.created:
        response.status_code = 200
    return _out(session, result.request)


@router.get("/access-requests")
def list_access_requests(
    session: SessionDep,
    current: CurrentUserDep,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AccessRequestOut]:
    """Own requests; a manager also sees direct reports'; IT sees those a manager approved."""
    if status and status not in STATUSES:
        raise ApiError(422, "invalid_input", "Unknown status.")
    me = current.user.id
    visible = [AccessRequest.user_id == me]
    if scope_for(current.roles, "access:approve"):
        visible.append(visible_user_filter(me, Scope.TEAM, AccessRequest.user_id))
    if scope_for(current.roles, "access:fulfil"):
        visible.append(AccessRequest.approved_by.is_not(None))
    query = (
        select(AccessRequest)
        .where(or_(*visible))
        .order_by(AccessRequest.created_at.desc(), AccessRequest.id.desc())
        .limit(limit)
    )
    if status:
        query = query.where(AccessRequest.status == status)
    return [_out(session, r) for r in session.scalars(query)]


@router.post("/access-requests/{request_id}/decision")
def decide_access_request(
    request_id: uuid.UUID,
    body: DecisionBody,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("access:approve"))],
) -> AccessRequestOut:
    request = service.get_request(session, request_id, lock=True)
    if request is None:
        raise ApiError(404, "not_found", "No such access request.")
    owner = session.get(User, request.user_id)
    if owner.id == access.current.user.id:
        raise _denied(access, request.id, 403, "You cannot decide on your own request.")
    if not access.allows(owner.id, owner.manager_id):
        raise _denied(access, request.id, 404, "No such access request.")
    try:
        service.decide(session, request, access.current.user, approve=body.decision == "approve")
    except AccessRuleError as error:
        raise _error(error) from None
    return _out(session, request)


@router.post("/access-requests/{request_id}/fulfil")
def fulfil_access_request(
    request_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("access:fulfil"))],
    body: FulfilBody | None = None,
) -> AccessRequestOut:
    request = service.get_request(session, request_id, lock=True)
    if request is None:
        raise ApiError(404, "not_found", "No such access request.")
    if request.user_id == access.current.user.id:
        raise _denied(access, request.id, 403, "You cannot fulfil your own request.")
    grant = body is None or body.decision == "fulfil"
    try:
        service.fulfil(session, request, access.current.user, grant=grant)
    except AccessRuleError as error:
        raise _error(error) from None
    return _out(session, request)


@router.get("/approvals")
def approval_inbox(session: SessionDep, current: CurrentUserDep) -> Inbox:
    """Everything waiting for the signed-in manager or IT agent, oldest first."""
    me, roles = current.user.id, current.roles
    approves_leave = scope_for(roles, "leave:approve")
    approves_access = scope_for(roles, "access:approve")
    fulfils = scope_for(roles, "access:fulfil")
    if not (approves_leave or approves_access or fulfils):
        audit.record(
            action="approvals.read", outcome=audit.DENIED, target_type="permission", actor_id=me
        )
        raise ApiError(403, "forbidden", "You do not have permission to do this.")
    reports = select(User.id).where(User.manager_id == me, User.id != me)

    def waiting(model, *conditions):
        return session.scalars(
            select(model).where(*conditions).order_by(model.created_at, model.id).limit(200)
        ).all()

    leave = (
        waiting(LeaveRequest, LeaveRequest.status == "pending", LeaveRequest.user_id.in_(reports))
        if approves_leave
        else []
    )
    to_approve = (
        waiting(
            AccessRequest,
            AccessRequest.status == PENDING_MANAGER,
            AccessRequest.user_id.in_(reports),
        )
        if approves_access
        else []
    )
    to_fulfil = (
        waiting(AccessRequest, AccessRequest.status == PENDING_IT, AccessRequest.user_id != me)
        if fulfils
        else []
    )
    return Inbox(
        leave_to_approve=[
            InboxLeaveOut(
                id=r.id,
                requester=session.get(User, r.user_id).full_name,
                leave_type=r.leave_type,
                start_date=r.start_date.isoformat(),
                end_date=r.end_date.isoformat(),
                days=r.days,
                reason=r.reason,
            )
            for r in leave
        ],
        access_to_approve=[_out(session, r) for r in to_approve],
        access_to_fulfil=[_out(session, r) for r in to_fulfil],
    )
