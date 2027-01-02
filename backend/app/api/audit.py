import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select

from app.adapters.db import audit
from app.adapters.db.models import AuditLog
from app.api.access import Access, require_permission
from app.api.deps import SessionDep
from app.core.errors import ApiError

router = APIRouter()


class AuditEntry(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str | None
    outcome: str
    details: dict[str, Any] | None
    request_id: str | None


@router.get("/audit-logs")
def list_audit_logs(
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("audit:read"))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: datetime | None = None,
    before_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
    outcome: Annotated[str | None, Query(pattern="^(success|denied|failure)$")] = None,
    actor_id: uuid.UUID | None = None,
) -> list[AuditEntry]:
    """Newest first. Pass the last entry's created_at (and id) for the next page."""
    if before_id is not None and before is None:
        raise ApiError(422, "invalid_input", "before_id requires before.")
    query = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
    if before:
        if before_id is not None:
            query = query.where(
                or_(
                    AuditLog.created_at < before,
                    and_(AuditLog.created_at == before, AuditLog.id < before_id),
                )
            )
        else:
            query = query.where(AuditLog.created_at < before)
    if action:
        query = query.where(AuditLog.action == action)
    if outcome:
        query = query.where(AuditLog.outcome == outcome)
    if actor_id:
        query = query.where(AuditLog.actor_id == actor_id)
    rows = session.scalars(query).all()
    audit.record(
        action="audit.read",
        outcome=audit.SUCCESS,
        target_type="audit_log",
        actor_id=access.current.user.id,
        session=session,
    )
    session.commit()
    return [AuditEntry.model_validate(row, from_attributes=True) for row in rows]
