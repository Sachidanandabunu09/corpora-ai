"""Interfaces the rest of the application depends on. Providers plug in behind them."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class ProviderError(Exception):
    """A model or embedding provider failed. `retryable` means another provider may succeed."""

    def __init__(self, provider: str, message: str, *, retryable: bool) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retryable = retryable


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class ChatResult:
    text: str
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int


class ChatModel(Protocol):
    def generate(
        self, messages: Sequence[ChatMessage], *, temperature: float = 0.0, max_tokens: int = 2048
    ) -> ChatResult: ...


class Embedder(Protocol):
    dimensions: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


@dataclass(frozen=True)
class ChunkRecord:
    id: str
    document_id: str
    text: str
    embedding: list[float]
    visibility: str  # general, hr or it
    is_current: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchHit:
    chunk_id: str
    document_id: str
    text: str
    score: float
    metadata: dict[str, Any]


class VectorStore(Protocol):
    def add(self, chunks: Sequence[ChunkRecord]) -> None: ...

    def search(
        self, embedding: Sequence[float], *, limit: int, allowed_visibilities: Collection[str]
    ) -> list[SearchHit]:
        """Return the closest chunks of current documents whose visibility is allowed. The
        filter is required, so a search can never run without a permission check."""
        ...

    def delete_document(self, document_id: str) -> None: ...
