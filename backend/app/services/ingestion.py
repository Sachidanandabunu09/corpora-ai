import hashlib
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db.models import EMBEDDING_DIMENSIONS, Document
from app.adapters.vector.pgvector import PgVectorStore
from app.domain.documents import parse_document, split_into_chunks
from app.domain.ports import ChunkRecord, Embedder

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DIRECTORY = REPO_ROOT / "data" / "policies"


@dataclass
class IngestReport:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)  # in the database, not on disk
    chunks_written: int = 0


def ingest_document(
    session: Session, embedder: Embedder, source_path: str, text: str, *, force: bool = False
) -> tuple[str, int]:
    """Store one document. Returns ("added" | "updated" | "unchanged", chunks written)."""
    if embedder.dimensions != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"The database stores {EMBEDDING_DIMENSIONS}-dimension vectors, "
            f"but the embedder produces {embedder.dimensions}"
        )
    store = PgVectorStore(session)
    content_hash = hashlib.sha256(text.encode()).hexdigest()
    document = session.scalar(select(Document).where(Document.source_path == source_path))
    if document and document.content_hash == content_hash and not force:
        return "unchanged", 0

    parsed = parse_document(text)
    pieces = split_into_chunks(parsed.title, parsed.body)
    vectors = embedder.embed_documents(pieces)  # before touching the database

    result = "updated" if document else "added"
    if document is None:
        document = Document(source_path=source_path)
        session.add(document)
    document.title = parsed.title
    document.department = parsed.department
    document.visibility = parsed.visibility
    document.version = parsed.version
    document.is_current = parsed.is_current
    document.content_hash = content_hash
    session.flush()
    store.delete_document(str(document.id))
    session.flush()
    store.add(
        [
            ChunkRecord(
                id=str(uuid.uuid4()),
                document_id=str(document.id),
                text=piece,
                embedding=vector,
                visibility=parsed.visibility,
                metadata={"position": position},
            )
            for position, (piece, vector) in enumerate(zip(pieces, vectors, strict=True))
        ]
    )
    session.commit()
    return result, len(pieces)


def ingest_directory(
    session: Session,
    embedder: Embedder,
    directory: Path = DEFAULT_DIRECTORY,
    *,
    root: Path = REPO_ROOT,
    force: bool = False,
) -> IngestReport:
    """Load every .md document in the directory. Files that did not change are skipped."""
    if embedder.dimensions != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"The database stores {EMBEDDING_DIMENSIONS}-dimension vectors, "
            f"but the embedder produces {embedder.dimensions}"
        )
    report = IngestReport()
    seen: set[str] = set()
    for path in sorted(directory.glob("*.md")):
        source_path = path.relative_to(root).as_posix()
        seen.add(source_path)
        text = path.read_text(encoding="utf-8")
        result, chunks = ingest_document(session, embedder, source_path, text, force=force)
        getattr(report, result).append(source_path)
        report.chunks_written += chunks

    for source_path in session.scalars(select(Document.source_path)):
        if source_path not in seen and (root / source_path).parent == directory:
            report.missing_files.append(source_path)
    return report
