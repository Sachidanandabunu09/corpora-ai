"""One message box for everything: the supervisor routes each message.

Streaming arrives with the web interface (P6.2); until then a reply is returned in one piece.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.adapters.db import audit
from app.adapters.db.models import Conversation, ConversationMessage
from app.adapters.db.session import SessionLocal
from app.adapters.vector.pgvector import PgVectorStore
from app.agents.departments import AgentContext, AgentReply, handle_hr, handle_it
from app.agents.supervisor import route_message
from app.api.access import Access, require_permission
from app.api.assistant import Graphs, finish_action, usable_action
from app.api.deps import SessionDep
from app.api.providers import get_chat_model, get_embedder
from app.core import clock
from app.core.config import settings
from app.core.errors import ApiError
from app.domain.answering import AnswerError, answer_question
from app.domain.permissions import scope_for
from app.domain.ports import ChatModel, Embedder, ProviderError
from app.domain.routing import DEPARTMENTS, HELP_TEXT, ROUTE_PERMISSIONS, TASK_OF_ROUTE, shortcut
from app.tools.client import ToolClient

router = APIRouter()
HR_ROUTES = {"leave_request", "leave_balance", "leave_status"}
IT_ROUTES = {"ticket_create", "ticket_status", "access_request", "access_status"}


class ChatContext(BaseModel):
    """What the client sends back next time, so a task can span several messages."""

    task: Literal["leave", "ticket", "access"] | None = None
    draft: dict[str, Any] | None = None
    action_id: uuid.UUID | None = None  # an action waiting for the employee's yes or no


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
    result = []
    for row in rows:
        count = session.query(ConversationMessage).filter_by(conversation_id=row.id).count()
        result.append(
            ConversationOut(
                id=row.id, title=row.title, updated_at=row.updated_at, message_count=count
            )
        )
    return result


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


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: uuid.UUID,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("policy:read"))],
) -> None:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != access.current.user.id:
        raise ApiError(404, "not_found", "No such conversation.")
    session.delete(conversation)
    session.commit()


def _context(reply: AgentReply) -> ChatContext:
    if reply.task is None:
        return ChatContext()
    waiting = reply.status == "needs_confirmation"
    return ChatContext(
        task=reply.task,  # type: ignore[arg-type]
        draft=reply.draft or None,
        action_id=uuid.UUID(reply.action_id) if waiting and reply.action_id else None,
    )


@router.post("/chat")
def chat(
    body: ChatRequest,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("policy:read"))],
    graphs: Graphs,
    model: Annotated[ChatModel, Depends(get_chat_model)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
) -> ChatResponse:
    current = access.current
    user = current.user
    incoming = body.context or ChatContext()

    conversation_id = body.conversation_id
    if conversation_id is None:
        row = Conversation(user_id=user.id, title=body.message.strip()[:72] or "New conversation")
        session.add(row)
        session.commit()
        conversation_id = row.id
    else:
        existing = session.get(Conversation, conversation_id)
        if existing is None or existing.user_id != user.id:
            raise ApiError(404, "not_found", "No such conversation.")

    def respond(route: str, reply: AgentReply) -> ChatResponse:
        session.add(
            ConversationMessage(conversation_id=conversation_id, role="user", content=body.message)
        )
        session.add(
            ConversationMessage(
                conversation_id=conversation_id,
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
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.updated_at = datetime.now(UTC)
        session.flush()
        audit.record(
            action="chat.message",
            outcome=audit.SUCCESS,
            target_type="conversation",
            target_id=str(conversation_id),
            actor_id=user.id,
            details={"route": route, "status": reply.status},
            session=session,
        )
        session.commit()
        return ChatResponse(
            conversation_id=conversation_id,
            route=route,
            department=DEPARTMENTS.get(route, "general"),
            status=reply.status,
            reply=reply.reply,
            citations=[CitationOut(**vars(c)) for c in reply.citations],
            summary=reply.summary,
            result_id=uuid.UUID(reply.result_id) if reply.result_id else None,
            context=_context(reply),
        )

    # A waiting action is confirmed or cancelled only by an exact yes or no, never by a model.
    answer = shortcut(body.message) if incoming.action_id else None
    if answer:
        action = usable_action(session, incoming.action_id, current)
        done = finish_action(graphs, action, approved=answer == "confirm")
        return respond(
            answer,
            AgentReply(
                done.status, done.reply, result_id=str(done.result_id) if done.result_id else None
            ),
        )

    try:
        route = route_message(model, body.message, incoming.task)
    except ProviderError:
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

    # A saved draft only carries over while the person stays on the same task.
    draft = incoming.draft if incoming.task and incoming.task == TASK_OF_ROUTE.get(route) else None
    agent_context = AgentContext(
        session=session,
        user=user,
        conversation_id=conversation_id,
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
    except ProviderError:
        raise ApiError(
            503, "model_unavailable", "The AI service is unavailable. Try again shortly."
        ) from None
    except AnswerError:
        raise ApiError(
            502, "bad_model_output", "The AI service gave an unusable reply. Try again."
        ) from None
    return respond(route, reply)
