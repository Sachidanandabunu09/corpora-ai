from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.adapters.db import audit
from app.adapters.vector.pgvector import PgVectorStore
from app.api.access import Access, ai_rate_limit, require_permission
from app.api.deps import SessionDep
from app.api.providers import get_chat_model, get_embedder
from app.core.config import settings
from app.core.errors import ApiError
from app.core.telemetry import emit
from app.domain.answering import AnswerError, answer_question
from app.domain.ports import ChatModel, Embedder, ProviderError

router = APIRouter()


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class CitationOut(BaseModel):
    number: int
    title: str
    source_path: str
    excerpt: str
    score: float


class UsageOut(BaseModel):
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int


class AskResponse(BaseModel):
    status: str
    answer: str
    citations: list[CitationOut]
    usage: UsageOut | None


@router.post("/ask")
def ask(
    body: AskRequest,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("policy:read"))],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    chat: Annotated[ChatModel, Depends(get_chat_model)],
    _rate_limit: Annotated[None, Depends(ai_rate_limit)],
) -> AskResponse:
    """Answer from company documents the user may read. Not the same as the later /chat."""
    actor = access.current.user.id
    try:
        answer = answer_question(
            body.question,
            access.current.roles,
            embedder=embedder,
            store=PgVectorStore(session),
            chat=chat,
            limit=settings.retrieval_limit,
            min_score=settings.min_retrieval_score,
        )
    except (ProviderError, AnswerError) as error:
        emit(
            "knowledge.answer_error",
            error_type=type(error).__name__,
            provider=error.provider if isinstance(error, ProviderError) else None,
            retryable=error.retryable if isinstance(error, ProviderError) else None,
        )
        audit.record(
            action="knowledge.ask",
            outcome=audit.FAILURE,
            target_type="question",
            actor_id=actor,
            details={"error": type(error).__name__, "question_length": len(body.question)},
        )
        if isinstance(error, ProviderError):
            raise ApiError(
                503, "model_unavailable", "The AI service is unavailable. Try again shortly."
            ) from None
        raise ApiError(
            502, "bad_model_output", "The AI service gave an unusable reply. Try again."
        ) from None

    # The question text is not stored: it may contain personal data.
    audit.record(
        action="knowledge.ask",
        outcome=audit.SUCCESS,
        target_type="question",
        actor_id=actor,
        details={
            "status": answer.status,
            "question_length": len(body.question),
            "sources": [c.source_path for c in answer.citations],
            "provider": answer.model.provider if answer.model else None,
            "model": answer.model.model if answer.model else None,
            "input_tokens": answer.model.input_tokens if answer.model else None,
            "output_tokens": answer.model.output_tokens if answer.model else None,
            "latency_ms": answer.model.latency_ms if answer.model else None,
        },
    )
    usage = answer.model
    return AskResponse(
        status=answer.status,
        answer=answer.text,
        citations=[CitationOut(**vars(c)) for c in answer.citations],
        usage=UsageOut(
            provider=usage.provider,
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=usage.latency_ms,
        )
        if usage
        else None,
    )
