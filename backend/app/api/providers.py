"""Chat model and embedder for requests. Tests replace these with fakes."""

from functools import lru_cache

from app.adapters.factory import ConfigError, build_chat_model, build_embedder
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
