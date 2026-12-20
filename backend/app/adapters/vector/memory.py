import math
from collections.abc import Collection, Sequence

from app.domain.ports import ChunkRecord, SearchHit


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class InMemoryVectorStore:
    """For tests and quick experiments. The PostgreSQL version arrives in Phase 2."""

    def __init__(self) -> None:
        self._chunks: dict[str, ChunkRecord] = {}

    def add(self, chunks: Sequence[ChunkRecord]) -> None:
        for chunk in chunks:
            self._chunks[chunk.id] = chunk

    def search(
        self, embedding: Sequence[float], *, limit: int, allowed_visibilities: Collection[str]
    ) -> list[SearchHit]:
        allowed = set(allowed_visibilities)
        scored = [
            (_cosine(embedding, chunk.embedding), chunk)
            for chunk in self._chunks.values()
            if chunk.visibility in allowed and chunk.is_current
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            SearchHit(chunk.id, chunk.document_id, chunk.text, score, chunk.metadata)
            for score, chunk in scored[:limit]
        ]

    def delete_document(self, document_id: str) -> None:
        self._chunks = {k: v for k, v in self._chunks.items() if v.document_id != document_id}
