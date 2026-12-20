"""Command line tasks.

Load the sample data:      uv run python -m app.cli seed
Check models and embeddings: uv run python -m app.cli smoke
Load policy documents:     uv run python -m app.cli ingest [--force]
Try a search as a user:    uv run python -m app.cli search EMAIL "question"
Measure retrieval:         uv run python -m app.cli eval-retrieval
Ask as a user:             uv run python -m app.cli ask EMAIL "question"
"""

import math
import sys

from sqlalchemy import select

from app.adapters.db.models import User, UserRole
from app.adapters.db.seed import seed
from app.adapters.db.session import SessionLocal
from app.adapters.factory import ConfigError, build_chat_model, build_embedder
from app.adapters.vector.pgvector import PgVectorStore
from app.core.config import settings
from app.domain.answering import AnswerError, answer_question
from app.domain.ports import ChatMessage, ProviderError
from app.domain.retrieval import retrieve
from app.services.evaluation import evaluate_retrieval, load_questions
from app.services.ingestion import REPO_ROOT, ingest_directory

USAGE = "Usage: python -m app.cli seed | smoke | ingest [--force] | search EMAIL QUESTION | eval-retrieval | ask EMAIL QUESTION"


def run_seed() -> int:
    if settings.environment == "production":
        print("Refusing to load sample users into a production environment.")
        return 1
    if not settings.seed_password:
        print("Set SEED_PASSWORD in backend/.env (at least 12 characters) and run again.")
        return 1
    with SessionLocal() as session:
        seed(session, settings.seed_password)
    print("Seeded sample users and leave balances.")
    return 0


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def run_smoke() -> int:
    """One real call per chat provider and a small embedding test. Costs a few free-tier calls."""
    failures = 0
    for name in (n.strip() for n in settings.chat_providers.split(",") if n.strip()):
        try:
            model = build_chat_model(settings.model_copy(update={"chat_providers": name}))
            reply = model.generate(
                [ChatMessage("user", "Reply with the single word: ready")], max_tokens=512
            )
            print(
                f"[OK] chat {reply.provider}/{reply.model}: {reply.text.strip()[:60]!r} "
                f"({reply.input_tokens} in, {reply.output_tokens} out, {reply.latency_ms} ms)"
            )
        except (ConfigError, ProviderError) as error:
            failures += 1
            print(f"[FAIL] chat {name}: {error}")
    try:
        embedder = build_embedder(settings)
        query = embedder.embed_query("How many days of annual leave do I get?")
        related, unrelated = embedder.embed_documents(
            [
                "Full-time employees get 20 days of annual leave per calendar year.",
                "Passwords must be at least 14 characters and use multi-factor authentication.",
            ]
        )
        good, bad = _cosine(query, related), _cosine(query, unrelated)
        verdict = "OK" if len(query) == embedder.dimensions and good > bad else "FAIL"
        failures += verdict == "FAIL"
        print(
            f"[{verdict}] embeddings {settings.embedding_model}: {len(query)} dimensions, "
            f"related {good:.3f} vs unrelated {bad:.3f}"
        )
    except (ConfigError, ProviderError) as error:
        failures += 1
        print(f"[FAIL] embeddings: {error}")
    return 1 if failures else 0


def run_ingest(args: list[str]) -> int:
    if args not in ([], ["--force"]):
        print(USAGE)
        return 2
    try:
        embedder = build_embedder(settings)
        with SessionLocal() as session:
            report = ingest_directory(session, embedder, force=bool(args))
    except (ConfigError, ProviderError) as error:
        print(f"Ingestion stopped: {error}")
        return 1
    print(
        f"Added {len(report.added)}, updated {len(report.updated)}, "
        f"unchanged {len(report.unchanged)}; {report.chunks_written} chunks written."
    )
    for path in report.missing_files:
        print(f"Warning: {path} is in the database but no longer on disk (not deleted).")
    return 0


def run_search(args: list[str]) -> int:
    if len(args) != 2:
        print(USAGE)
        return 2
    email, question = args[0].strip().lower(), args[1]
    try:
        embedder = build_embedder(settings)
        with SessionLocal() as session:
            user = session.scalar(select(User).where(User.email == email))
            if user is None:
                print(f"No user with email {email}")
                return 1
            roles = list(session.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
            hits = retrieve(question, roles, embedder=embedder, store=PgVectorStore(session))
    except (ConfigError, ProviderError) as error:
        print(f"Search failed: {error}")
        return 1
    print(f"Roles: {', '.join(sorted(roles))}")
    for rank, hit in enumerate(hits, 1):
        preview = " / ".join(hit.text.splitlines()[1:])[:110]
        print(f"{rank}. {hit.score:.3f}  {hit.metadata['title']}: {preview}")
    if not hits:
        print("No documents found. Did you run ingest?")
    return 0


def run_ask(args: list[str]) -> int:
    if len(args) != 2:
        print(USAGE)
        return 2
    email, question = args[0].strip().lower(), args[1]
    try:
        embedder, chat = build_embedder(settings), build_chat_model(settings)
        with SessionLocal() as session:
            user = session.scalar(select(User).where(User.email == email))
            if user is None:
                print(f"No user with email {email}")
                return 1
            roles = list(session.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
            answer = answer_question(
                question,
                roles,
                embedder=embedder,
                store=PgVectorStore(session),
                chat=chat,
                limit=settings.retrieval_limit,
                min_score=settings.min_retrieval_score,
            )
    except (ConfigError, ProviderError, AnswerError) as error:
        print(f"Could not answer: {error}")
        return 1
    print(f"Roles: {', '.join(sorted(roles))}")
    print(f"[{answer.status}] {answer.text}")
    for citation in answer.citations:
        print(
            f"  [{citation.number}] {citation.title} ({citation.score:.3f}): {citation.excerpt[:90]!r}"
        )
    if answer.model:
        print(
            f"  {answer.model.provider}/{answer.model.model}: {answer.model.input_tokens} in, "
            f"{answer.model.output_tokens} out, {answer.model.latency_ms} ms"
        )
    return 0


def run_eval_retrieval() -> int:
    """Recall@5 and mean reciprocal rank on the 50 test questions (answerable ones only)."""
    try:
        embedder = build_embedder(settings)
        questions = load_questions(REPO_ROOT / "evals" / "questions.jsonl")
        with SessionLocal() as session:
            store = PgVectorStore(session)
            scores = evaluate_retrieval(
                questions, lambda q, roles: retrieve(q, roles, embedder=embedder, store=store)
            )
    except (ConfigError, ProviderError) as error:
        print(f"Evaluation stopped: {error}")
        return 1
    print(f"Questions with a source document: {scores.questions}")
    print(f"Recall@5: {scores.recall:.1%}   (target: at least 90%)")
    print(f"Mean reciprocal rank: {scores.mrr:.3f}")
    for miss in scores.misses:
        print(f"  missed: {miss}")
    return 0


def main(argv: list[str]) -> int:
    simple = {"seed": run_seed, "smoke": run_smoke, "eval-retrieval": run_eval_retrieval}
    with_args = {"ingest": run_ingest, "search": run_search, "ask": run_ask}
    command, args = (argv[0], argv[1:]) if argv else ("", [])
    if command in simple and not args:
        return simple[command]()
    if command in with_args:
        return with_args[command](args)
    print(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
