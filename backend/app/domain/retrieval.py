from collections.abc import Iterable
from time import perf_counter

from app.core.telemetry import emit
from app.domain.permissions import scope_for
from app.domain.ports import Embedder, ProviderError, SearchHit, VectorStore

# Which permission unlocks which document visibility.
VISIBILITY_PERMISSIONS = {"general": "policy:read", "hr": "hr_doc:read", "it": "it_doc:read"}


def allowed_visibilities(roles: Iterable[str]) -> set[str]:
    roles = tuple(roles)
    return {v for v, p in VISIBILITY_PERMISSIONS.items() if scope_for(roles, p) is not None}


def retrieve(
    question: str,
    roles: Iterable[str],
    *,
    embedder: Embedder,
    store: VectorStore,
    limit: int = 5,
) -> list[SearchHit]:
    """The closest chunks of current documents that these roles are allowed to read."""
    visibilities = allowed_visibilities(roles)
    if not question.strip() or not visibilities:
        return []
    started = perf_counter()
    try:
        hits = store.search(
            embedder.embed_query(question), limit=limit, allowed_visibilities=visibilities
        )
    except ProviderError as error:
        emit(
            "rag.retrieval.error",
            provider=error.provider,
            retryable=error.retryable,
            duration_ms=round((perf_counter() - started) * 1000),
        )
        raise
    emit(
        "rag.retrieval",
        duration_ms=round((perf_counter() - started) * 1000),
        hit_count=len(hits),
        limit=limit,
        visibility_count=len(visibilities),
    )
    return hits
