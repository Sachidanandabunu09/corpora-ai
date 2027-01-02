"""One message box for everything: the supervisor routes each message."""

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.adapters.db import audit
from app.adapters.db.models import Conversation, ConversationMessage, LeaveRequest, PendingAction
from app.adapters.db.session import SessionLocal
from app.adapters.vector.pgvector import PgVectorStore
from app.agents.common import fingerprint
from app.agents.departments import AgentContext, AgentReply, handle_hr, handle_it
from app.agents.supervisor import route_message
from app.api.access import Access, ai_rate_limit, require_permission
from app.api.assistant import Graphs, finish_action, usable_action
from app.api.deps import SessionDep
from app.api.providers import get_chat_model, get_checkpointer, get_embedder
from app.core import clock
from app.core.config import settings
from app.core.errors import ApiError
from app.core.telemetry import emit
from app.domain.answering import AnswerError, answer_question
from app.domain.permissions import scope_for
from app.domain.ports import ChatModel, Embedder, ProviderError
from app.domain.routing import DEPARTMENTS, HELP_TEXT, ROUTE_PERMISSIONS, TASK_OF_ROUTE, shortcut
from app.tools.client import ToolClient

router = APIRouter()
HR_ROUTES = {"leave_request", "leave_balance", "leave_status"}
IT_ROUTES = {"ticket_create", "ticket_status", "access_request", "access_status"}
MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


class ChatContext(BaseModel):
    task: Literal["leave", "ticket", "access"] | None = None
    draft: dict[str, Any] | None = None
    action_id: uuid.UUID | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None
    context: ChatContext | None = None


class CitationOut(BaseModel):
    number: int
    title: str
    source_path: str
    excerpt: str
    score: float


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    route: str
    department: str
    status: str
    reply: str
    citations: list[CitationOut]
    summary: str | None
    result_id: uuid.UUID | None
    context: ChatContext


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    updated_at: Any
    message_count: int


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    metadata_json: dict[str, Any] | None
    created_at: Any


def _context(reply: AgentReply) -> ChatContext:
    if reply.task is None:
        return ChatContext()
    waiting = reply.status == "needs_confirmation"
    return ChatContext(
        task=reply.task,  # type: ignore[arg-type]
        draft=reply.draft or None,
        action_id=uuid.UUID(reply.action_id) if waiting and reply.action_id else None,
    )


def _is_leave_cancel_intent(message: str) -> bool:
    text = message.casefold()
    cancel = re.search(r"\b(cancel|cancelling|withdraw|withdrawal|call off)\b", text)
    leave_ref = re.search(r"\b(leave|time off|request|pending)\b", text)
    date_ref = re.search(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
        r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
        r"dec(?:ember)?)\b|\b20\d{2}\b",
        text,
    )
    return bool(cancel and (leave_ref or date_ref))


def _requested_leave_dates(message: str) -> tuple[date, date] | None:
    text = message.casefold()
    year_match = re.search(r"\b(20\d{2})\b", text)
    month_match = re.search(
        r"\b(january|february|march|april|may|june|july|august|september|october|"
        r"november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\b",
        text,
    )
    if not year_match or not month_match:
        return None
    days = [
        int(value)
        for value in re.findall(r"\b([0-3]?\d)(?:st|nd|rd|th)?\b", text)
        if 1 <= int(value) <= 31
    ]
    if len(days) < 2:
        return None
    try:
        month = MONTHS[month_match.group(1)]
        return date(int(year_match.group(1)), month, days[0]), date(
            int(year_match.group(1)), month, days[1]
        )
    except ValueError:
        return None


def _leave_cancel_reply(session, user, conversation_id, message: str) -> AgentReply:
    pending = list(
        session.scalars(
            select(LeaveRequest)
            .where(LeaveRequest.user_id == user.id, LeaveRequest.status == "pending")
            .order_by(LeaveRequest.start_date, LeaveRequest.created_at)
        )
    )
    if not pending:
        return AgentReply("answered", "You don't have any pending leave requests to cancel.")

    requested_dates = _requested_leave_dates(message)
    if requested_dates:
        pending = [
            request
            for request in pending
            if (request.start_date, request.end_date) == requested_dates
        ]

    if len(pending) > 1:
        choices = "\n".join(
            f"- {r.leave_type.title()} leave: {r.start_date:%d %b %Y} to "
            f"{r.end_date:%d %b %Y} ({r.days} working days)"
            for r in pending
        )
        return AgentReply(
            "needs_input",
            "You have more than one pending leave request. Which one should I cancel?\n"
            + choices
            + "\nPlease specify its exact date range and year.",
            task="leave",
            draft={"intent": "cancel_leave"},
        )
    if not pending:
        return AgentReply(
            "answered",
            "I couldn't find a pending leave request matching those dates. "
            "Check the dates and year, then try again.",
        )

    request = pending[0]
    payload = {"request_id": str(request.id)}
    action = PendingAction(
        user_id=user.id,
        conversation_id=conversation_id,
        action="leave.cancel",
        params={"payload": payload},
        params_hash=fingerprint(str(user.id), "leave.cancel", payload),
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    session.add(action)
    session.flush()
    audit.record(
        action="assistant.leave.cancel.proposed",
        outcome=audit.SUCCESS,
        target_type="leave_request",
        target_id=str(request.id),
        actor_id=user.id,
        session=session,
    )
    return AgentReply(
        "needs_confirmation",
        f"Please confirm: cancel your pending {request.leave_type} leave request "
        f"from {request.start_date:%d %b %Y} to {request.end_date:%d %b %Y} "
        f"({request.days} working days)? Reply yes to cancel or no to keep it.",
        task="leave",
        action_id=str(action.id),
        summary=f"Cancel {request.leave_type} leave, {request.start_date} to {request.end_date}",
    )


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("policy:read"))],
) -> list[ConversationOut]:
    rows = session.scalars(
        select(Conversation)
        .where(Conversation.user_id == access.current.user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(100)
    ).all()
    return [
        ConversationOut(
            id=row.id,
            title=row.title,
            updated_at=row.updated_at,
            message_count=session.query(ConversationMessage)
            .filter_by(conversation_id=row.id)
            .count(),
        )
        for row in rows
    ]


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def conversation_messages(
    conversation_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("policy:read"))],
) -> list[MessageOut]:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != access.current.user.id:
        raise ApiError(404, "not_found", "No such conversation.")
    rows = session.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.created_at.asc())
    ).all()
    return [MessageOut.model_validate(row, from_attributes=True) for row in rows]


def _delete_conversation_rows(
    session: SessionDep, conversation: Conversation, checkpointer: Any
) -> None:
    pending = session.scalars(
        select(PendingAction).where(PendingAction.conversation_id == conversation.id)
    ).all()
    thread_ids = [
        str(action.params["thread_id"])
        for action in pending
        if isinstance(action.params, dict) and action.params.get("thread_id")
    ]
    try:
        session.execute(
            delete(PendingAction).where(PendingAction.conversation_id == conversation.id)
        )
        session.delete(conversation)
        session.commit()
    except Exception:
        session.rollback()
        raise
    delete_thread = getattr(checkpointer, "delete_thread", None)
    if delete_thread:
        for thread_id in thread_ids:
            try:
                delete_thread(thread_id)
            except Exception as error:  # noqa: BLE001
                emit("conversation.checkpoint_cleanup_failed", error_type=type(error).__name__)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("policy:read"))],
    checkpointer: Annotated[Any, Depends(get_checkpointer)],
) -> None:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != access.current.user.id:
        raise ApiError(404, "not_found", "No such conversation.")
    _delete_conversation_rows(session, conversation, checkpointer)


@router.post("/chat")
def chat(
    body: ChatRequest,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("policy:read"))],
    graphs: Graphs,
    model: Annotated[ChatModel, Depends(get_chat_model)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    _rate_limit: Annotated[None, Depends(ai_rate_limit)],
) -> ChatResponse:
    current, user = access.current, access.current.user
    incoming = body.context or ChatContext()
    conversation_id = body.conversation_id
    if conversation_id is not None:
        existing = session.get(Conversation, conversation_id)
        if existing is None or existing.user_id != user.id:
            raise ApiError(404, "not_found", "No such conversation.")
    created_new = False

    def ensure_conversation() -> uuid.UUID:
        nonlocal conversation_id, created_new
        if conversation_id is None:
            row = Conversation(
                user_id=user.id, title=body.message.strip()[:72] or "New conversation"
            )
            session.add(row)
            session.commit()
            conversation_id = row.id
            created_new = True
        return conversation_id

    def discard_new_conversation() -> None:
        if not created_new or conversation_id is None:
            return
        try:
            session.rollback()
            conversation = session.get(Conversation, conversation_id)
            if conversation is not None:
                _delete_conversation_rows(session, conversation, graphs.checkpointer)
        except Exception as cleanup_error:  # noqa: BLE001
            emit(
                "conversation.cleanup_failed",
                error_type=type(cleanup_error).__name__,
            )

    def respond(route: str, reply: AgentReply) -> ChatResponse:
        current_id = ensure_conversation()
        session.add(
            ConversationMessage(conversation_id=current_id, role="user", content=body.message)
        )
        session.add(
            ConversationMessage(
                conversation_id=current_id,
                role="assistant",
                content=reply.reply,
                metadata_json={
                    "route": route,
                    "status": reply.status,
                    "citations": [vars(c) for c in reply.citations],
                    "summary": reply.summary,
                    "result_id": reply.result_id,
                    "context": _context(reply).model_dump(mode="json"),
                },
            )
        )
        conversation = session.get(Conversation, current_id)
        if conversation is not None:
            conversation.updated_at = datetime.now(UTC)
        session.flush()
        audit.record(
            action="chat.message",
            outcome=audit.SUCCESS,
            target_type="conversation",
            target_id=str(current_id),
            actor_id=user.id,
            details={"route": route, "status": reply.status},
            session=session,
        )
        session.commit()
        emit(
            "chat.response",
            conversation_id=str(current_id),
            route=route,
            status=reply.status,
        )
        return ChatResponse(
            conversation_id=current_id,
            route=route,
            department=DEPARTMENTS.get(route, "general"),
            status=reply.status,
            reply=reply.reply,
            citations=[CitationOut(**vars(c)) for c in reply.citations],
            summary=reply.summary,
            result_id=uuid.UUID(reply.result_id) if reply.result_id else None,
            context=_context(reply),
        )

    answer = shortcut(body.message) if incoming.action_id else None
    if answer:
        action = usable_action(session, incoming.action_id, current)
        if conversation_id is not None and conversation_id != action.conversation_id:
            raise ApiError(404, "not_found", "No such pending action.")
        conversation_id = action.conversation_id
        done = finish_action(session, graphs, action, approved=answer == "confirm")
        return respond(
            answer,
            AgentReply(
                done.status,
                done.reply,
                result_id=str(done.result_id) if done.result_id else None,
            ),
        )

    # Deterministic cancellation handling runs before the supervisor model.
    continuing_leave_cancellation = (
        incoming.task == "leave"
        and bool(incoming.draft)
        and incoming.draft.get("intent") == "cancel_leave"
    )
    if _is_leave_cancel_intent(body.message) or continuing_leave_cancellation:
        if scope_for(current.roles, "leave:create") is None:
            return respond("leave_cancel", AgentReply("refused", "You do not have access to that."))
        current_id = ensure_conversation()
        reply = _leave_cancel_reply(session, user, current_id, body.message)
        return respond("leave_cancel", reply)

    try:
        route = route_message(model, body.message, incoming.task)
    except ProviderError as error:
        emit(
            "chat.provider_error",
            provider=error.provider,
            retryable=error.retryable,
        )
        raise ApiError(
            503, "model_unavailable", "The AI service is unavailable. Try again shortly."
        ) from None

    permission = ROUTE_PERMISSIONS[route]
    if scope_for(current.roles, permission) is None:
        audit.record(
            action=permission,
            outcome=audit.DENIED,
            target_type="chat_route",
            target_id=route,
            actor_id=user.id,
        )
        return respond(route, AgentReply("refused", "You do not have access to that."))

    draft = incoming.draft if incoming.task and incoming.task == TASK_OF_ROUTE.get(route) else None
    current_id = ensure_conversation()
    agent_context = AgentContext(
        session=session,
        user=user,
        conversation_id=current_id,
        message=body.message,
        draft=draft,
        today=clock.today(),
        leave_graph=graphs.leave,
        ticket_graph=graphs.ticket,
        access_graph=graphs.access,
        tools=lambda: ToolClient(SessionLocal, user.id),
    )
    try:
        if route in HR_ROUTES:
            reply = handle_hr(route, agent_context)
        elif route in IT_ROUTES:
            reply = handle_it(route, agent_context)
        elif route == "knowledge":
            result = answer_question(
                body.message,
                current.roles,
                embedder=embedder,
                store=PgVectorStore(session),
                chat=model,
                limit=settings.retrieval_limit,
                min_score=settings.min_retrieval_score,
            )
            reply = AgentReply(result.status, result.text, citations=result.citations)
        else:
            reply = AgentReply("answered", HELP_TEXT)
    except ProviderError as error:
        emit(
            "chat.provider_error",
            provider=error.provider,
            retryable=error.retryable,
        )
        discard_new_conversation()
        raise ApiError(
            503, "model_unavailable", "The AI service is unavailable. Try again shortly."
        ) from None
    except AnswerError as error:
        emit("chat.answer_error", error_type=type(error).__name__, route=route)
        discard_new_conversation()
        raise ApiError(
            502, "bad_model_output", "The AI service gave an unusable reply. Try again."
        ) from None
    return respond(route, reply)
