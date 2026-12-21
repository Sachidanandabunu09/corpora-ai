import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.adapters.db import audit
from app.adapters.db.models import Conversation, PendingAction
from app.agents.leave_graph import (
    NotWaitingError,
    Outcome,
    params_hash,
    resume_leave_run,
    start_leave_run,
)
from app.api.access import Access, require_permission
from app.api.deps import SessionDep
from app.api.providers import get_leave_graph
from app.core import clock
from app.core.errors import ApiError
from app.domain.ports import ProviderError

router = APIRouter()


class DraftIn(BaseModel):
    leave_type: str | None = Field(default=None, max_length=20)
    start_date: date | None = None
    end_date: date | None = None
    reason: str | None = Field(default=None, max_length=500)


class AssistantRequest(BaseModel):
    message: str = Field(min_length=3, max_length=1000)
    conversation_id: uuid.UUID | None = None
    draft: DraftIn | None = None  # what the assistant returned last time, if it asked for more


class AssistantResponse(BaseModel):
    conversation_id: uuid.UUID
    status: str
    reply: str
    draft: dict[str, Any]
    action_id: uuid.UUID | None
    summary: str | None
    request_id: uuid.UUID | None


def _response(conversation_id: uuid.UUID, outcome: Outcome) -> AssistantResponse:
    return AssistantResponse(
        conversation_id=conversation_id,
        status=outcome.status,
        reply=outcome.reply,
        draft=outcome.draft,
        action_id=uuid.UUID(outcome.action_id) if outcome.action_id else None,
        summary=outcome.summary,
        request_id=uuid.UUID(outcome.request_id) if outcome.request_id else None,
    )


@router.post("/leave/assistant")
def leave_assistant(
    body: AssistantRequest,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:create"))],
    graph: Annotated[Any, Depends(get_leave_graph)],
) -> AssistantResponse:
    """Understand a leave request in plain words. Nothing is submitted until it is confirmed."""
    user = access.current.user
    if body.conversation_id:
        conversation = session.get(Conversation, body.conversation_id)
        if conversation is None or conversation.user_id != user.id:
            raise ApiError(404, "not_found", "No such conversation.")
    else:
        conversation = Conversation(user_id=user.id, title="Leave request")
        session.add(conversation)
        session.commit()
    try:
        outcome = start_leave_run(
            graph,
            user_id=user.id,
            conversation_id=conversation.id,
            message=body.message,
            draft=body.draft.model_dump(mode="json", exclude_none=True) if body.draft else None,
            today=clock.today(),
        )
    except ProviderError:
        raise ApiError(
            503, "model_unavailable", "The AI service is unavailable. Try again shortly."
        ) from None
    audit.record(
        action="assistant.leave",
        outcome=audit.SUCCESS,
        target_type="conversation",
        target_id=str(conversation.id),
        actor_id=user.id,
        details={"status": outcome.status},
    )
    return _response(conversation.id, outcome)


def _usable_action(session: SessionDep, action_id: uuid.UUID, user_id: uuid.UUID) -> PendingAction:
    action = session.scalar(select(PendingAction).where(PendingAction.id == action_id))
    if action is None or action.user_id != user_id:
        raise ApiError(404, "not_found", "No such pending action.")
    if action.status != "pending":
        raise ApiError(409, "not_pending", f"This action is already {action.status}.")
    if action.expires_at <= datetime.now(UTC):
        action.status = "expired"
        session.commit()
        raise ApiError(409, "expired", "This confirmation has expired. Please ask again.")
    if params_hash(str(user_id), action.params["leave"]) != action.params_hash:
        audit.record(
            action="assistant.leave.tampered",
            outcome=audit.FAILURE,
            target_type="pending_action",
            target_id=str(action.id),
            actor_id=user_id,
        )
        raise ApiError(
            409, "integrity_check_failed", "This action no longer matches what was confirmed."
        )
    return action


def _finish(
    session: SessionDep, graph: Any, action: PendingAction, *, approved: bool
) -> AssistantResponse:
    try:
        outcome = resume_leave_run(graph, action.params["thread_id"], approved=approved)
    except NotWaitingError:
        raise ApiError(409, "not_pending", "This action was already handled.") from None
    except ProviderError:
        raise ApiError(
            503, "model_unavailable", "The AI service is unavailable. Try again shortly."
        ) from None
    return _response(action.conversation_id, outcome)


@router.post("/actions/{action_id}/confirm")
def confirm_action(
    action_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:create"))],
    graph: Annotated[Any, Depends(get_leave_graph)],
) -> AssistantResponse:
    action = _usable_action(session, action_id, access.current.user.id)
    return _finish(session, graph, action, approved=True)


@router.post("/actions/{action_id}/cancel")
def cancel_action(
    action_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("leave:create"))],
    graph: Annotated[Any, Depends(get_leave_graph)],
) -> AssistantResponse:
    action = _usable_action(session, action_id, access.current.user.id)
    return _finish(session, graph, action, approved=False)
