"""Leave operations on the database. Each public function is one transaction."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import LeaveBalance, LeaveRequest, User, UserRole
from app.domain.leave import COMPANY_HOLIDAYS, LeaveRuleError, check_dates


@dataclass(frozen=True)
class BalanceView:
    leave_type: str
    year: int
    total_days: int
    used_days: int
    pending_days: int

    @property
    def available_days(self) -> int:
        return self.total_days - self.used_days - self.pending_days


@dataclass(frozen=True)
class ApplyResult:
    request: LeaveRequest
    created: bool
    warnings: list[str]


def _pending_days(session: Session, user_id: uuid.UUID, leave_type: str, year: int) -> int:
    total = session.scalar(
        select(func.coalesce(func.sum(LeaveRequest.days), 0)).where(
            LeaveRequest.user_id == user_id,
            LeaveRequest.leave_type == leave_type,
            LeaveRequest.status == "pending",
            func.extract("year", LeaveRequest.start_date) == year,
        )
    )
    return int(total)


def _balance_row(
    session: Session, user_id: uuid.UUID, leave_type: str, year: int, *, lock: bool = False
) -> LeaveBalance:
    query = select(LeaveBalance).where(
        LeaveBalance.user_id == user_id,
        LeaveBalance.leave_type == leave_type,
        LeaveBalance.year == year,
    )
    balance = session.scalar(query.with_for_update() if lock else query)
    if balance is None:
        raise LeaveRuleError("no_balance", f"There is no {leave_type} leave balance for {year}.")
    return balance


def balances(session: Session, user_id: uuid.UUID, year: int) -> list[BalanceView]:
    rows = session.scalars(
        select(LeaveBalance)
        .where(LeaveBalance.user_id == user_id, LeaveBalance.year == year)
        .order_by(LeaveBalance.leave_type)
    )
    return [
        BalanceView(
            b.leave_type,
            b.year,
            b.total_days,
            b.used_days,
            _pending_days(session, user_id, b.leave_type, year),
        )
        for b in rows
    ]


@dataclass(frozen=True)
class LeavePlan:
    """What applying would do, worked out without writing anything."""

    days: int
    warnings: list[str]
    available_before: int
    approver_id: uuid.UUID


def plan(
    session: Session,
    user: User,
    *,
    leave_type: str,
    start_date: date,
    end_date: date,
    today: date,
    holidays: frozenset[date] = COMPANY_HOLIDAYS,
    lock: bool = False,
) -> LeavePlan:
    """Check every rule for a request. Raises LeaveRuleError if it would be refused."""
    manager = session.get(User, user.manager_id) if user.manager_id else None
    is_manager = (
        session.get(UserRole, (manager.id, "manager")) is not None if manager is not None else False
    )
    if manager is None or not manager.is_active or not is_manager or manager.id == user.id:
        raise LeaveRuleError(
            "no_approver", "You have no manager set, so there is nobody to approve this request."
        )
    check = check_dates(leave_type, start_date, end_date, today, holidays)
    balance = _balance_row(session, user.id, leave_type, start_date.year, lock=lock)
    overlap = session.scalar(
        select(LeaveRequest.id).where(
            LeaveRequest.user_id == user.id,
            LeaveRequest.status.in_(["pending", "approved"]),
            LeaveRequest.start_date <= end_date,
            LeaveRequest.end_date >= start_date,
        )
    )
    if overlap:
        raise LeaveRuleError(
            "overlap", "You already have leave requested for some of these dates.", 409
        )
    used = _pending_days(session, user.id, leave_type, start_date.year)
    available = balance.total_days - balance.used_days - used
    if check.days > available:
        raise LeaveRuleError(
            "balance_insufficient",
            f"You have {available} {leave_type} leave days available but asked for {check.days}.",
            409,
        )
    return LeavePlan(check.days, check.warnings, available, user.manager_id)


def apply(
    session: Session,
    user: User,
    *,
    leave_type: str,
    start_date: date,
    end_date: date,
    reason: str | None,
    idempotency_key: str,
    today: date,
    holidays: frozenset[date] = COMPANY_HOLIDAYS,
) -> ApplyResult:
    """Create a pending request. Repeating the same call with the same key changes nothing."""
    existing = session.scalar(
        select(LeaveRequest).where(
            LeaveRequest.user_id == user.id, LeaveRequest.idempotency_key == idempotency_key
        )
    )
    if existing:
        return _repeat(existing, leave_type, start_date, end_date, reason)

    check = plan(
        session,
        user,
        leave_type=leave_type,
        start_date=start_date,
        end_date=end_date,
        today=today,
        holidays=holidays,
        lock=True,  # the lock serialises concurrent requests
    )

    request = LeaveRequest(
        user_id=user.id,
        leave_type=leave_type,
        start_date=start_date,
        end_date=end_date,
        days=check.days,
        reason=reason,
        status="pending",
        idempotency_key=idempotency_key,
    )
    session.add(request)
    try:
        session.flush()
    except IntegrityError:  # a concurrent call with the same key won the race
        session.rollback()
        existing = session.scalar(
            select(LeaveRequest).where(
                LeaveRequest.user_id == user.id, LeaveRequest.idempotency_key == idempotency_key
            )
        )
        if existing is None:
            raise
        return _repeat(existing, leave_type, start_date, end_date, reason)
    audit.record(
        action="leave.apply",
        outcome=audit.SUCCESS,
        target_type="leave_request",
        target_id=str(request.id),
        actor_id=user.id,
        details={"leave_type": leave_type, "days": check.days},
        session=session,
    )
    session.commit()
    return ApplyResult(request, True, check.warnings)


def _repeat(
    existing: LeaveRequest, leave_type: str, start: date, end: date, reason: str | None
) -> ApplyResult:
    same = (existing.leave_type, existing.start_date, existing.end_date, existing.reason) == (
        leave_type,
        start,
        end,
        reason,
    )
    if not same:
        raise LeaveRuleError(
            "idempotency_key_reused",
            "That Idempotency-Key was already used for a different request.",
            409,
        )
    return ApplyResult(existing, False, [])


def get_request(
    session: Session, request_id: uuid.UUID, *, lock: bool = False
) -> LeaveRequest | None:
    query = select(LeaveRequest).where(LeaveRequest.id == request_id)
    return session.scalar(query.with_for_update() if lock else query)


def decide(
    session: Session, request: LeaveRequest, approver: User, *, approve: bool, now: datetime
) -> LeaveRequest:
    """Approve or reject a pending request. The caller has already checked permission."""
    if request.status != "pending":
        raise LeaveRuleError("not_pending", f"This request is already {request.status}.", 409)
    if approve:
        balance = _balance_row(
            session, request.user_id, request.leave_type, request.start_date.year, lock=True
        )
        if balance.total_days - balance.used_days < request.days:
            raise LeaveRuleError(
                "balance_insufficient", "The balance no longer covers this request.", 409
            )
        balance.used_days += request.days
    request.status = "approved" if approve else "rejected"
    request.decided_by = approver.id
    request.decided_at = now
    audit.record(
        action="leave.decision",
        outcome=audit.SUCCESS,
        target_type="leave_request",
        target_id=str(request.id),
        actor_id=approver.id,
        details={"decision": request.status, "days": request.days},
        session=session,
    )
    session.commit()
    return request


def cancel(session: Session, request: LeaveRequest, user: User) -> LeaveRequest:
    if request.status != "pending":
        raise LeaveRuleError(
            "not_pending",
            f"Only pending requests can be cancelled; this one is {request.status}.",
            409,
        )
    request.status = "cancelled"
    audit.record(
        action="leave.cancel",
        outcome=audit.SUCCESS,
        target_type="leave_request",
        target_id=str(request.id),
        actor_id=user.id,
        session=session,
    )
    session.commit()
    return request
