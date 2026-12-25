import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import LeaveRequest, User
from app.adapters.db.scoping import visible_user_filter
from app.api.access import Access, require_permission
from app.api.deps import SessionDep
from app.core import clock
from app.core.errors import ApiError
from app.domain.leave import LeaveRuleError
from app.services import leave as service

router = APIRouter()
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]


class ApplyBody(BaseModel):
    leave_type: Literal["annual", "sick", "casual"]
    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=500)


class DecisionBody(BaseModel):
    decision: Literal["approve", "reject"]


class LeaveRequestOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    leave_type: str
    start_date: date
    end_date: date
    days: int
    reason: str | None
    status: str
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    created_at: datetime
    requester: str | None = None
    decider: str | None = None


class ApplyResponse(LeaveRequestOut):
    warnings: list[str]
    duplicate: bool


class BalanceOut(BaseModel):
    leave_type: str
    year: int
    total_days: int
    used_days: int
    pending_days: int
    available_days: int


def rule_error(error: LeaveRuleError) -> ApiError:
    return ApiError(error.status_code, error.code, error.message)


def deny(
    access: Access, target_type: str, target_id: str, status: int, code: str, message: str
) -> ApiError:
    audit.record(
        action=access.permission,
        outcome=audit.DENIED,
        target_type=target_type,
        target_id=target_id,
        actor_id=access.current.user.id,
        details={"scope": access.scope.name},
    )
    return ApiError(status, code, message)


def _named(session: Session, request: LeaveRequest) -> LeaveRequestOut:
    """The request with names, so screens need no user list."""
    out = LeaveRequestOut.model_validate(request, from_attributes=True)
    owner = session.get(User, request.user_id)
    decider = session.get(User, request.decided_by) if request.decided_by else None
    out.requester = owner.full_name if owner else None
    out.decider = decider.full_name if decider else None
    return out


@router.get("/leave/balances")
def leave_balances(
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave_balance:read"))],
    year: int | None = Query(default=None, ge=2000, le=2100),
    user_id: uuid.UUID | None = None,
) -> list[BalanceOut]:
    owner = access.current.user
    if user_id and user_id != owner.id:
        target = session.get(User, user_id)
        if target is None or not access.allows(target.id, target.manager_id):
            raise deny(access, "user", str(user_id), 404, "not_found", "No such user.")
        owner = target
    rows = service.balances(session, owner.id, year or clock.today().year)
    return [BalanceOut(**vars(b), available_days=b.available_days) for b in rows]


@router.get("/leave/requests")
def list_leave_requests(
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:read"))],
    status: Annotated[str | None, Query(pattern="^(pending|approved|rejected|cancelled)$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[LeaveRequestOut]:
    query = (
        select(LeaveRequest)
        .where(visible_user_filter(access.current.user.id, access.scope, LeaveRequest.user_id))
        .order_by(LeaveRequest.created_at.desc(), LeaveRequest.id.desc())
        .limit(limit)
    )
    if status:
        query = query.where(LeaveRequest.status == status)
    return [_named(session, r) for r in session.scalars(query)]


@router.post("/leave/requests", status_code=201)
def apply_for_leave(
    body: ApplyBody,
    response: Response,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:create"))],
    idempotency_key: Key,
) -> ApplyResponse:
    try:
        result = service.apply(
            session,
            access.current.user,
            leave_type=body.leave_type,
            start_date=body.start_date,
            end_date=body.end_date,
            reason=body.reason,
            idempotency_key=idempotency_key,
            today=clock.today(),
        )
    except LeaveRuleError as error:
        raise rule_error(error) from None
    if not result.created:
        response.status_code = 200
    data = LeaveRequestOut.model_validate(result.request, from_attributes=True).model_dump()
    return ApplyResponse(**data, warnings=result.warnings, duplicate=not result.created)


@router.post("/leave/requests/{request_id}/decision")
def decide_leave(
    request_id: uuid.UUID,
    body: DecisionBody,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:approve"))],
) -> LeaveRequestOut:
    request = service.get_request(session, request_id, lock=True)
    owner = session.get(User, request.user_id) if request else None
    if request is None or owner is None:
        raise ApiError(404, "not_found", "No such leave request.")
    if owner.id == access.current.user.id:
        raise deny(
            access,
            "leave_request",
            str(request.id),
            403,
            "forbidden",
            "You cannot decide on your own request.",
        )
    if not access.allows(owner.id, owner.manager_id):
        raise deny(
            access, "leave_request", str(request.id), 404, "not_found", "No such leave request."
        )
    try:
        decided = service.decide(
            session,
            request,
            access.current.user,
            approve=body.decision == "approve",
            now=datetime.now(UTC),
        )
    except LeaveRuleError as error:
        raise rule_error(error) from None
    return LeaveRequestOut.model_validate(decided, from_attributes=True)


@router.post("/leave/requests/{request_id}/cancel")
def cancel_leave(
    request_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:create"))],
) -> LeaveRequestOut:
    request = service.get_request(session, request_id, lock=True)
    if request is None or request.user_id != access.current.user.id:
        raise ApiError(404, "not_found", "No such leave request.")
    try:
        cancelled = service.cancel(session, request, access.current.user)
    except LeaveRuleError as error:
        raise rule_error(error) from None
    return LeaveRequestOut.model_validate(cancelled, from_attributes=True)
