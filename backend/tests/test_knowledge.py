from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.db.models import Document, DocumentChunk
from app.adapters.vector.pgvector import PgVectorStore
from app.domain.documents import DocumentFormatError, parse_document, split_into_chunks
from app.domain.retrieval import allowed_visibilities, retrieve
from app.services.evaluation import evaluate_retrieval, load_questions
from app.services.ingestion import DEFAULT_DIRECTORY, REPO_ROOT, ingest_directory
from tests.fakes import FakeEmbedder

SAMPLE = "---\ntitle: Sample\ndepartment: hr\nvisibility: general\nversion: 3\nis_current: false\n---\n\n# Sample\n\n- One.\n- Two.\n"


def test_parse_document_reads_front_matter() -> None:
    document = parse_document(SAMPLE)

    assert (document.title, document.department, document.visibility) == ("Sample", "hr", "general")
    assert (document.version, document.is_current) == (3, False)
    assert document.body.startswith("# Sample")


@pytest.mark.parametrize(
    "text",
    [
        "no front matter",
        "---\ntitle: x\n",
        "---\ntitle: x\ndepartment: hr\n---\nbody",
        "---\ntitle: x\ndepartment: hr\nvisibility: secret\n---\nbody",
        "---\ntitle: x\ndepartment: hr\nvisibility: hr\nversion: two\n---\nbody",
    ],
)
def test_parse_document_rejects_bad_files(text: str) -> None:
    with pytest.raises(DocumentFormatError):
        parse_document(text)


def test_chunks_keep_lines_whole_and_start_with_the_title() -> None:
    body = "# Heading\n" + "\n".join(f"- Rule number {i} says something useful." for i in range(30))

    chunks = split_into_chunks("Policy", body, max_chars=200)

    assert len(chunks) > 1
    assert all(c.startswith("Policy\n") for c in chunks)
    assert all(line.startswith("- Rule") for c in chunks for line in c.splitlines()[1:])
    assert sum(len(c.splitlines()) - 1 for c in chunks) == 30
    assert split_into_chunks("Empty", "# Only a heading") == []


def test_ingest_loads_the_sample_policies_and_skips_unchanged(session: Session) -> None:
    first = ingest_directory(session, FakeEmbedder())
    second = ingest_directory(session, FakeEmbedder())

    assert len(first.added) == 11 and first.chunks_written >= 11
    assert len(second.unchanged) == 11 and not second.added and second.chunks_written == 0
    old = session.scalar(select(Document).where(Document.source_path.like("%leave-policy-2025.md")))
    assert old.is_current is False and old.version == 1
    restricted = session.scalar(select(Document).where(Document.source_path.like("%compensation%")))
    assert restricted.visibility == "hr"


def test_ingest_updates_changed_documents_and_replaces_chunks(
    session: Session, tmp_path: Path
) -> None:
    (tmp_path / "a.md").write_text(SAMPLE.replace("is_current: false", "is_current: true"))
    ingest_directory(session, FakeEmbedder(), tmp_path, root=tmp_path)
    (tmp_path / "a.md").write_text(
        SAMPLE.replace("is_current: false", "is_current: true") + "- Three.\n"
    )

    report = ingest_directory(session, FakeEmbedder(), tmp_path, root=tmp_path)
    assert report.updated == ["a.md"]
    chunk = session.scalar(select(DocumentChunk))
    assert "Three." in chunk.content
    assert session.scalar(select(func.count()).select_from(DocumentChunk)) == 1

    (tmp_path / "a.md").unlink()
    assert ingest_directory(session, FakeEmbedder(), tmp_path, root=tmp_path).missing_files == [
        "a.md"
    ]


def test_ingest_refuses_vectors_of_the_wrong_size(session: Session) -> None:
    class Small(FakeEmbedder):
        dimensions = 8

    with pytest.raises(ValueError, match="1536"):
        ingest_directory(session, Small())


def search(session: Session, question: str, roles: list[str], limit: int = 5):
    return retrieve(
        question, roles, embedder=FakeEmbedder(), store=PgVectorStore(session), limit=limit
    )


def sources(hits) -> list[str]:
    return [Path(h.metadata["source_path"]).stem for h in hits]


def test_allowed_visibilities_follow_the_permission_matrix() -> None:
    assert allowed_visibilities(["employee"]) == {"general"}
    assert allowed_visibilities(["employee", "manager"]) == {"general"}
    assert allowed_visibilities(["employee", "hr_staff"]) == {"general", "hr"}
    assert allowed_visibilities(["employee", "it_support"]) == {"general", "it"}
    assert allowed_visibilities(["employee", "hr_staff", "it_support"]) == {"general", "hr", "it"}
    assert allowed_visibilities(["system_admin"]) == {"general"}
    assert allowed_visibilities([]) == set()


def test_retrieval_finds_the_right_document(session: Session) -> None:
    ingest_directory(session, FakeEmbedder())

    hits = search(session, "How many days of annual leave do I get each year?", ["employee"])

    assert sources(hits)[0] == "leave-policy"
    assert 0 < hits[0].score <= 1
    assert hits[0].metadata["title"] == "Leave Policy"


def test_outdated_documents_are_never_returned(session: Session) -> None:
    ingest_directory(session, FakeEmbedder())

    hits = search(session, "annual leave 18 days carry forward 10 days", ["employee"], limit=20)

    assert "leave-policy-2025" not in sources(hits)


def test_restricted_documents_are_hidden_from_other_roles(session: Session) -> None:
    ingest_directory(session, FakeEmbedder())
    question = "When are salary reviews held and who approves an increase above 15 percent?"

    employee = sources(search(session, question, ["employee"], limit=50))
    manager = sources(search(session, question, ["employee", "manager"], limit=50))
    it = sources(search(session, question, ["employee", "it_support"], limit=50))
    hr = sources(search(session, question, ["employee", "hr_staff"]))

    assert "compensation-guidelines" not in employee + manager + it
    assert hr[0] == "compensation-guidelines"
    runbook = "Notify the IT lead within 30 minutes of a confirmed incident"
    assert "incident-runbook" not in sources(
        search(session, runbook, ["employee", "hr_staff"], limit=50)
    )
    assert sources(search(session, runbook, ["employee", "it_support"]))[0] == "incident-runbook"


def test_blank_questions_and_unknown_roles_return_nothing(session: Session) -> None:
    ingest_directory(session, FakeEmbedder())

    assert search(session, "   ", ["employee"]) == []
    assert search(session, "annual leave", ["nobody"]) == []


def test_retrieval_scores_count_hits_and_misses() -> None:
    questions = [
        {"id": "Q1", "role": "employee", "question": "a", "source": "leave-policy"},
        {"id": "Q2", "role": "employee", "question": "b", "source": "expenses"},
        {"id": "Q3", "role": "employee", "question": "c", "source": None},
    ]
    from app.domain.ports import SearchHit

    def fake_search(question: str, roles: list[str]) -> list[SearchHit]:
        path = {"a": "data/policies/leave-policy.md", "b": "data/policies/vpn-guide.md"}[question]
        return [
            SearchHit("c", "d", "t", 0.5, {"source_path": "data/policies/x.md"}),
            SearchHit("c", "d", "t", 0.4, {"source_path": path}),
        ]

    scores = evaluate_retrieval(questions, fake_search)

    assert (scores.questions, scores.found_in_top_k) == (2, 1)
    assert scores.recall == 0.5 and scores.mrr == 0.25
    assert scores.misses == ["Q2 (employee): b"]


def test_question_file_matches_the_policies() -> None:
    questions = load_questions(REPO_ROOT / "evals" / "questions.jsonl")
    available = {p.stem for p in DEFAULT_DIRECTORY.glob("*.md")}

    assert len(questions) == 50
    assert {q["source"] for q in questions if q["source"]} <= available
