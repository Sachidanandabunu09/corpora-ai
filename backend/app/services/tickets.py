"""Ticket operations on the database. Each public function is one transaction."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import Ticket, TicketEvent, User, UserRole
from app.domain.tickets import OPEN_STATUSES, PRIORITIES, TicketRuleError, check_transition


@dataclass(frozen=True)
class CreateResult:
    ticket: Ticket
    created: bool


def _same(ticket: Ticket, title: str, description: str, priority: str) -> bool:
    return (ticket.title, ticket.description, ticket.priority) == (title, description, priority)


def plan(session: Session, user: User, *, title: str, priority: str) -> None:
    """Refuse a ticket that would be invalid or a duplicate. Writes nothing."""
    if priority not in PRIORITIES:
        raise TicketRuleError(
            "invalid_priority", f"Priority must be one of {', '.join(PRIORITIES)}."
        )
    duplicate = session.scalar(
        select(Ticket.id).where(
            Ticket.user_id == user.id,
            func.lower(Ticket.title) == title.strip().lower(),
            Ticket.status.in_(OPEN_STATUSES),
        )
    )
    if duplicate:
        raise TicketRuleError(
            "duplicate_ticket", "You already have an open ticket with this title.", 409
        )


def create(
    session: Session,
    user: User,
    *,
    title: str,
    description: str,
    priority: str,
    idempotency_key: str,
) -> CreateResult:
    """Open a ticket. Repeating the same call with the same key changes nothing."""
    existing = session.scalar(
        select(Ticket).where(Ticket.user_id == user.id, Ticket.idempotency_key == idempotency_key)
    )
    if existing:
        return _repeat(existing, title, description, priority)
    plan(session, user, title=title, priority=priority)
    ticket = Ticket(
        user_id=user.id,
        title=title.strip(),
        description=description.strip(),
        priority=priority,
        status="open",
        idempotency_key=idempotency_key,
    )
    session.add(ticket)
    try:
        session.flush()
    except IntegrityError:  # a concurrent call with the same key won the race
        session.rollback()
        existing = session.scalar(
            select(Ticket).where(
                Ticket.user_id == user.id, Ticket.idempotency_key == idempotency_key
            )
        )
        if existing is None:
            raise
        return _repeat(existing, title, description, priority)
    audit.record(
        action="ticket.create",
        outcome=audit.SUCCESS,
        target_type="ticket",
        target_id=str(ticket.id),
        actor_id=user.id,
        details={"priority": priority},
        session=session,
    )
    session.commit()
    return CreateResult(ticket, True)


def _repeat(existing: Ticket, title: str, description: str, priority: str) -> CreateResult:
    if not _same(existing, title.strip(), description.strip(), priority):
        raise TicketRuleError(
            "idempotency_key_reused",
            "That Idempotency-Key was already used for a different ticket.",
            409,
        )
    return CreateResult(existing, False)


def get_ticket(session: Session, ticket_id: uuid.UUID, *, lock: bool = False) -> Ticket | None:
    query = select(Ticket).where(Ticket.id == ticket_id)
    return session.scalar(query.with_for_update() if lock else query)


def _history(session: Session, ticket: Ticket, actor: User, before: tuple) -> None:
    """One history row for each field that really changed."""
    status, priority, assignee_id = before
    changes = []
    if ticket.status != status:
        changes.append(("status", f"{status} to {ticket.status}".replace("_", " ")))
    if ticket.priority != priority:
        changes.append(("priority", f"{priority} to {ticket.priority}"))
    if ticket.assignee_id != assignee_id:
        agent = session.get(User, ticket.assignee_id) if ticket.assignee_id else None
        changes.append(("assignee", agent.full_name if agent else "nobody"))
    for kind, body in changes:
        session.add(TicketEvent(ticket_id=ticket.id, actor_id=actor.id, kind=kind, body=body))


def add_comment(
    session: Session, ticket: Ticket, actor: User, *, body: str, resolve: bool, key: str
) -> TicketEvent:
    """Add a comment, or a resolution note that also resolves. The caller checks permission."""
    text = body.strip()
    kind = "resolution" if resolve else "comment"
    if not text:
        raise TicketRuleError("invalid_comment", "Write something first.")
    existing = session.scalar(
        select(TicketEvent).where(
            TicketEvent.actor_id == actor.id, TicketEvent.idempotency_key == key
        )
    )
    if existing:
        if (existing.ticket_id, existing.kind, existing.body) != (ticket.id, kind, text):
            raise TicketRuleError(
                "key_reused", "That request key was already used for something else.", 409
            )
        return existing
    if ticket.status == "closed":
        raise TicketRuleError("ticket_closed", "A closed ticket cannot be changed.", 409)
    event = TicketEvent(
        ticket_id=ticket.id, actor_id=actor.id, kind=kind, body=text, idempotency_key=key
    )
    session.add(event)
    if resolve:
        before = (ticket.status, ticket.priority, ticket.assignee_id)
        check_transition(ticket.status, "resolved")
        ticket.status = "resolved"
        _history(session, ticket, actor, before)
    audit.record(
        action="ticket.comment",
        outcome=audit.SUCCESS,
        target_type="ticket",
        target_id=str(ticket.id),
        actor_id=actor.id,
        details={"kind": kind},
        session=session,
    )
    session.commit()
    return event


def update(session: Session, ticket: Ticket, actor: User, changes: dict[str, Any]) -> Ticket:
    """Apply an IT agent's changes (status, priority, assignee). Permission is checked by the caller."""
    if ticket.status == "closed":
        if "status" in changes and changes["status"] != ticket.status:
            check_transition(ticket.status, changes["status"])
        if any(key != "status" or value != ticket.status for key, value in changes.items()):
            raise TicketRuleError("ticket_closed", "A closed ticket cannot be changed.", 409)
    before = (ticket.status, ticket.priority, ticket.assignee_id)
    if "status" in changes:
        check_transition(ticket.status, changes["status"])
        ticket.status = changes["status"]
    if "priority" in changes:
        if changes["priority"] not in PRIORITIES:
            raise TicketRuleError(
                "invalid_priority", f"Priority must be one of {', '.join(PRIORITIES)}."
            )
        ticket.priority = changes["priority"]
    if "assignee_id" in changes:
        assignee_id = changes["assignee_id"]
        if assignee_id is not None:
            assignee = session.get(User, assignee_id)
            is_support = session.scalar(
                select(UserRole.role).where(
                    UserRole.user_id == assignee_id, UserRole.role == "it_support"
                )
            )
            if assignee is None or not assignee.is_active or not is_support:
                raise TicketRuleError(
                    "invalid_assignee",
                    "Tickets can only be assigned to active IT support staff.",
                )
        ticket.assignee_id = assignee_id
    _history(session, ticket, actor, before)
    audit.record(
        action="ticket.update",
        outcome=audit.SUCCESS,
        target_type="ticket",
        target_id=str(ticket.id),
        actor_id=actor.id,
        details={k: str(v) if v is not None else None for k, v in changes.items()},
        session=session,
    )
    session.commit()
    return ticket
