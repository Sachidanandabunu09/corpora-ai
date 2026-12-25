import uuid
from collections.abc import Collection, Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.adapters.db.models import Document, DocumentChunk
from app.domain.ports import ChunkRecord, SearchHit


class PgVectorStore:
    """Vector search in PostgreSQL. Visibility and currentness come from the document row, so
    the `visibility` and `is_current` fields of a ChunkRecord are ignored when adding."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, chunks: Sequence[ChunkRecord]) -> None:
        for chunk in chunks:
            self.session.add(
                DocumentChunk(
                    id=uuid.UUID(chunk.id),
                    document_id=uuid.UUID(chunk.document_id),
                    position=int(chunk.metadata["position"]),
                    content=chunk.text,
                    embedding=list(chunk.embedding),
                )
            )

    def search(
        self, embedding: Sequence[float], *, limit: int, allowed_visibilities: Collection[str]
    ) -> list[SearchHit]:
        if not allowed_visibilities:
            return []
        distance = DocumentChunk.embedding.cosine_distance(list(embedding))
        rows = self.session.execute(
            select(DocumentChunk, Document, distance.label("distance"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.is_current.is_(True), Document.visibility.in_(allowed_visibilities))
            .order_by(distance)
            .limit(limit)
        )
        return [
            SearchHit(
                chunk_id=str(chunk.id),
                document_id=str(document.id),
                text=chunk.content,
                score=1.0 - float(dist),
                metadata={
                    "title": document.title,
                    "source_path": document.source_path,
                    "department": document.department,
                    "version": document.version,
                    "position": chunk.position,
                },
            )
            for chunk, document, dist in rows
        ]

    def delete_document(self, document_id: str) -> None:
        self.session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id == uuid.UUID(document_id))
        )
