import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.adapters.db import audit
from app.adapters.db.models import Ticket
from app.adapters.db.scoping import visible_user_filter
from app.api.access import Access, require_permission
from app.api.deps import SessionDep
from app.core.errors import ApiError
from app.domain.tickets import TicketRuleError
from app.services import tickets as service

router = APIRouter()
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
Priority = Literal["low", "medium", "high"]
Status = Literal["open", "in_progress", "resolved", "closed"]


class TicketIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=5, max_length=2000)
    priority: Priority = "medium"


class TicketPatch(BaseModel):
    status: Status | None = None
    priority: Priority | None = None
    assignee_id: uuid.UUID | None = None  # send null to unassign


class TicketOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    description: str
    priority: str
    status: str
    assignee_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class CreatedTicket(TicketOut):
    duplicate: bool


def rule_error(error: TicketRuleError) -> ApiError:
    return ApiError(error.status_code, error.code, error.message)


def _visible(access: Access, ticket: Ticket | None) -> Ticket:
    """Tickets outside the caller's scope look exactly like tickets that do not exist."""
    if ticket is None or not access.allows(ticket.user_id):
        if ticket is not None:
            audit.record(
                action=access.permission,
                outcome=audit.DENIED,
                target_type="ticket",
                target_id=str(ticket.id),
                actor_id=access.current.user.id,
                details={"scope": access.scope.name},
            )
        raise ApiError(404, "not_found", "No such ticket.")
    return ticket


@router.post("/tickets", status_code=201)
def create_ticket(
    body: TicketIn,
    response: Response,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("ticket:create"))],
    idempotency_key: Key,
) -> CreatedTicket:
    try:
        result = service.create(
            session,
            access.current.user,
            title=body.title,
            description=body.description,
            priority=body.priority,
            idempotency_key=idempotency_key,
        )
    except TicketRuleError as error:
        raise rule_error(error) from None
    if not result.created:
        response.status_code = 200
    data = TicketOut.model_validate(result.ticket, from_attributes=True).model_dump()
    return CreatedTicket(**data, duplicate=not result.created)


@router.get("/tickets")
def list_tickets(
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("ticket:read"))],
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[TicketOut]:
    query = (
        select(Ticket)
        .where(visible_user_filter(access.current.user.id, access.scope, Ticket.user_id))
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(limit)
    )
    if status:
        query = query.where(Ticket.status == status)
    return [TicketOut.model_validate(t, from_attributes=True) for t in session.scalars(query)]


@router.get("/tickets/{ticket_id}")
def read_ticket(
    ticket_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("ticket:read"))],
) -> TicketOut:
    ticket = _visible(access, service.get_ticket(session, ticket_id))
    return TicketOut.model_validate(ticket, from_attributes=True)


@router.patch("/tickets/{ticket_id}")
def update_ticket(
    ticket_id: uuid.UUID,
    body: TicketPatch,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("ticket:update"))],
) -> TicketOut:
    ticket = service.get_ticket(session, ticket_id, lock=True)
    if ticket is None:
        raise ApiError(404, "not_found", "No such ticket.")
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    if not changes:
        raise ApiError(422, "invalid_input", "Send at least one field to change.")
    try:
        updated = service.update(session, ticket, access.current.user, changes)
    except TicketRuleError as error:
        raise rule_error(error) from None
    return TicketOut.model_validate(updated, from_attributes=True)
