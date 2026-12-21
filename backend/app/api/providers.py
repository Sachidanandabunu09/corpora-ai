"""Chat model and embedder for requests. Tests replace these with fakes."""

from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.adapters.db.session import SessionLocal
from app.adapters.factory import ConfigError, build_chat_model, build_embedder
from app.agents.leave_graph import build_leave_graph
from app.core import clock
from app.core.config import settings
from app.core.errors import ApiError
from app.domain.ports import ChatModel, Embedder


@lru_cache
def _chat() -> ChatModel:
    return build_chat_model()


@lru_cache
def _embedder() -> Embedder:
    return build_embedder()


def get_chat_model() -> ChatModel:
    try:
        return _chat()
    except ConfigError as error:
        raise ApiError(503, "not_configured", str(error)) from None


def get_embedder() -> Embedder:
    try:
        return _embedder()
    except ConfigError as error:
        raise ApiError(503, "not_configured", str(error)) from None


@lru_cache
def _checkpointer() -> PostgresSaver:
    """Saved workflow state lives in PostgreSQL, so a paused workflow survives a restart."""
    pool = ConnectionPool(
        settings.database_url,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    saver = PostgresSaver(pool)
    saver.setup()  # creates the checkpoint tables the first time
    return saver


def get_checkpointer() -> Any:
    return _checkpointer()


def get_leave_graph(
    chat: Annotated[ChatModel, Depends(get_chat_model)],
    checkpointer: Annotated[Any, Depends(get_checkpointer)],
) -> Any:
    return build_leave_graph(
        chat=chat,
        session_factory=SessionLocal,
        today_fn=lambda: clock.today(),
        checkpointer=checkpointer,
        confirmation_minutes=settings.pending_action_minutes,
    )
