"""Plain-language assistants (leave, IT tickets) and the shared confirm and cancel actions.

Nothing is created until the employee confirms the proposed action.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.adapters.db import audit
from app.adapters.db.models import Conversation, PendingAction
from app.agents.common import NotWaitingError, Outcome, fingerprint
from app.agents.leave_graph import start_leave_run
from app.agents.ticket_graph import start_ticket_run
from app.api.access import Access, require_permission
from app.api.deps import CurrentUserDep, SessionDep
from app.api.providers import GraphRegistry, get_graphs
from app.core import clock
from app.core.errors import ApiError
from app.domain.permissions import scope_for
from app.domain.ports import ProviderError

router = APIRouter()
Graphs = Annotated[GraphRegistry, Depends(get_graphs)]

# The permission needed to confirm or cancel each kind of action.
ACTION_PERMISSIONS = {
    "leave.apply": "leave:create",
    "ticket.create": "ticket:create",
    "access.request": "access:request",
    "leave.cancel": "leave:create",
}


class LeaveDraftIn(BaseModel):
    leave_type: str | None = Field(default=None, max_length=20)
    start_date: date | None = None
    end_date: date | None = None
    reason: str | None = Field(default=None, max_length=500)


class TicketDraftIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    priority: str | None = Field(default=None, max_length=10)


class LeaveAssistantRequest(BaseModel):
    message: str = Field(min_length=3, max_length=1000)
    conversation_id: uuid.UUID | None = None
    draft: LeaveDraftIn | None = None  # what the assistant returned last time, if it asked for more


class TicketAssistantRequest(BaseModel):
    message: str = Field(min_length=3, max_length=2000)
    conversation_id: uuid.UUID | None = None
    draft: TicketDraftIn | None = None


class AssistantResponse(BaseModel):
    conversation_id: uuid.UUID
    status: str
    reply: str
    draft: dict[str, Any]
    action_id: uuid.UUID | None
    summary: str | None
    result_id: uuid.UUID | None  # the leave request or ticket, once created


def _response(conversation_id: uuid.UUID, outcome: Outcome) -> AssistantResponse:
    return AssistantResponse(
        conversation_id=conversation_id,
        status=outcome.status,
        reply=outcome.reply,
        draft=outcome.draft,
        action_id=uuid.UUID(outcome.action_id) if outcome.action_id else None,
        summary=outcome.summary,
        result_id=uuid.UUID(outcome.result_id) if outcome.result_id else None,
    )


def _conversation(
    session: SessionDep, user_id: uuid.UUID, wanted: uuid.UUID | None, title: str
) -> uuid.UUID:
    if wanted:
        existing = session.get(Conversation, wanted)
        if existing is None or existing.user_id != user_id:
            raise ApiError(404, "not_found", "No such conversation.")
        return existing.id
    conversation = Conversation(user_id=user_id, title=title)
    session.add(conversation)
    session.commit()
    return conversation.id


def _unavailable() -> ApiError:
    return ApiError(503, "model_unavailable", "The AI service is unavailable. Try again shortly.")


@router.post("/leave/assistant")
def leave_assistant(
    body: LeaveAssistantRequest,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:create"))],
    graphs: Graphs,
) -> AssistantResponse:
    """Understand a leave request in plain words. Nothing is submitted until it is confirmed."""
    user = access.current.user
    conversation_id = _conversation(session, user.id, body.conversation_id, "Leave request")
    try:
        outcome = start_leave_run(
            graphs.leave(),
            user_id=user.id,
            conversation_id=conversation_id,
            message=body.message,
            draft=body.draft.model_dump(mode="json", exclude_none=True) if body.draft else None,
            today=clock.today(),
        )
    except ProviderError:
        raise _unavailable() from None
    audit.record(
        action="assistant.leave",
        outcome=audit.SUCCESS,
        target_type="conversation",
        target_id=str(conversation_id),
        actor_id=user.id,
        details={"status": outcome.status},
    )
    return _response(conversation_id, outcome)


@router.post("/tickets/assistant")
def ticket_assistant(
    body: TicketAssistantRequest,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("ticket:create"))],
    graphs: Graphs,
) -> AssistantResponse:
    """Describe an IT problem in plain words. Offers any documented fix, then asks before raising a ticket."""
    user = access.current.user
    conversation_id = _conversation(session, user.id, body.conversation_id, "IT support")
    try:
        outcome = start_ticket_run(
            graphs.ticket(),
            user_id=user.id,
            conversation_id=conversation_id,
            message=body.message,
            draft=body.draft.model_dump(exclude_none=True) if body.draft else None,
        )
    except ProviderError:
        raise _unavailable() from None
    audit.record(
        action="assistant.ticket",
        outcome=audit.SUCCESS,
        target_type="conversation",
        target_id=str(conversation_id),
        actor_id=user.id,
        details={"status": outcome.status},
    )
    return _response(conversation_id, outcome)


def usable_action(
    session: SessionDep, action_id: uuid.UUID, current: CurrentUserDep
) -> PendingAction:
    user_id = current.user.id
    action = session.scalar(select(PendingAction).where(PendingAction.id == action_id))
    if action is None or action.user_id != user_id:
        raise ApiError(404, "not_found", "No such pending action.")
    permission = ACTION_PERMISSIONS.get(action.action)
    if permission is None or scope_for(current.roles, permission) is None:
        audit.record(
            action=permission or action.action,
            outcome=audit.DENIED,
            target_type="pending_action",
            target_id=str(action.id),
            actor_id=user_id,
        )
        raise ApiError(403, "forbidden", "You do not have permission to do this.")
    if action.status != "pending":
        raise ApiError(409, "not_pending", f"This action is already {action.status}.")
    if action.expires_at <= datetime.now(UTC):
        action.status = "expired"
        session.commit()
        raise ApiError(409, "expired", "This confirmation has expired. Please ask again.")
    if fingerprint(str(user_id), action.action, action.params["payload"]) != action.params_hash:
        audit.record(
            action="assistant.tampered",
            outcome=audit.FAILURE,
            target_type="pending_action",
            target_id=str(action.id),
            actor_id=user_id,
        )
        raise ApiError(
            409, "integrity_check_failed", "This action no longer matches what was confirmed."
        )
    return action


def finish_action(
    graphs: GraphRegistry, action: PendingAction, *, approved: bool
) -> AssistantResponse:
    from app.agents.common import resume_run

    try:
        outcome = resume_run(
            graphs.for_action(action.action), action.params["thread_id"], approved=approved
        )
    except NotWaitingError:
        raise ApiError(409, "not_pending", "This action was already handled.") from None
    except ProviderError:
        raise _unavailable() from None
    return _response(action.conversation_id, outcome)


@router.post("/actions/{action_id}/confirm")
def confirm_action(
    action_id: uuid.UUID, session: SessionDep, current: CurrentUserDep, graphs: Graphs
) -> AssistantResponse:
    return finish_action(graphs, usable_action(session, action_id, current), approved=True)


@router.post("/actions/{action_id}/cancel")
def cancel_action(
    action_id: uuid.UUID, session: SessionDep, current: CurrentUserDep, graphs: Graphs
) -> AssistantResponse:
    return finish_action(graphs, usable_action(session, action_id, current), approved=False)
