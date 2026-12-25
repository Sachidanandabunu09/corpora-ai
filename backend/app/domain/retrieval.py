from collections.abc import Iterable

from app.domain.permissions import scope_for
from app.domain.ports import Embedder, SearchHit, VectorStore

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
    return store.search(
        embedder.embed_query(question), limit=limit, allowed_visibilities=visibilities
    )
