"""Command line tasks.

Load the sample data:      uv run python -m app.cli seed
Create an administrator:   uv run python -m app.cli create-admin EMAIL "Full Name"
Check models and embeddings: uv run python -m app.cli smoke
Load policy documents:     uv run python -m app.cli ingest [--force]
Try a search as a user:    uv run python -m app.cli search EMAIL "question"
Measure retrieval:         uv run python -m app.cli eval-retrieval
Ask as a user:             uv run python -m app.cli ask EMAIL "question"
Measure answers:           uv run python -m app.cli eval-answers [--delay SECONDS] [--limit N]
Measure routing:           uv run python -m app.cli eval-routing
Supervisor vs one agent:   uv run python -m app.cli eval-compare [--delay SECONDS] [--questions N]
"""

import getpass
import json
import math
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.adapters.db.models import User, UserRole
from app.adapters.db.seed import seed
from app.adapters.db.session import SessionLocal
from app.adapters.factory import ConfigError, build_chat_model, build_embedder
from app.adapters.vector.pgvector import PgVectorStore
from app.agents.access_graph import extract_access_draft
from app.agents.leave_graph import extract_leave_draft
from app.agents.supervisor import route_message
from app.agents.ticket_graph import extract_ticket_draft
from app.core import clock
from app.core.config import settings
from app.domain.answering import AnswerError, answer_question
from app.domain.ports import ChatMessage, ProviderError
from app.domain.retrieval import retrieve
from app.services.comparison import compare
from app.services.evaluation import (
    evaluate_answers,
    evaluate_retrieval,
    evaluate_routing,
    evaluate_workflow_extraction,
    load_questions,
    wilson_interval,
)
from app.services.ingestion import REPO_ROOT, ingest_directory
from app.services.users import UserRuleError, create_user

ROUTING_DELAY = 1.0  # seconds between model calls, to respect free-tier limits
USAGE = "Usage: python -m app.cli create-admin EMAIL NAME | seed | smoke | ingest [--force] | search EMAIL QUESTION | eval-retrieval | ask EMAIL QUESTION | eval-answers [--delay S] [--limit N] [--output PATH] | eval-workflows [--delay S] [--output PATH] | eval-routing | eval-compare [--delay S] [--questions N]"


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


def run_create_admin(args: list[str]) -> int:
    """The first account in production. The password is typed, never passed as an argument."""
    if len(args) != 2:
        print(USAGE)
        return 2
    password = getpass.getpass("Password (12+ characters): ")
    if password != getpass.getpass("Repeat password: "):
        print("The passwords do not match.")
        return 1
    try:
        with SessionLocal() as session:
            user = create_user(
                session,
                email=args[0],
                full_name=args[1],
                department="it",
                password=password,
                roles=["system_admin"],
            )
    except UserRuleError as error:
        print(error.message)
        return 1
    print(f"Administrator {user.email} created.")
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


def _percent(successes: int, total: int) -> str:
    low, high = wilson_interval(successes, total)
    rate = successes / total if total else 0.0
    return f"{successes}/{total} = {rate:.1%} (95% range {low:.0%} to {high:.0%})"


def run_eval_answers(args: list[str]) -> int:
    """Run the labeled questions through retrieval, answering and grading."""
    delay, limit, output_path, rest = 3.0, None, None, list(args)
    try:
        while rest:
            flag, value = rest.pop(0), rest.pop(0)
            if flag == "--delay":
                delay = float(value)
            elif flag == "--limit":
                limit = int(value)
            elif flag == "--output":
                output_path = value
            else:
                raise ValueError(flag)
    except (ValueError, IndexError):
        print(USAGE)
        return 2
    try:
        embedder, answerer = build_embedder(settings), build_chat_model(settings)
        try:  # grade with a different model from the one that answered, when possible
            judge = build_chat_model(settings.model_copy(update={"chat_providers": "groq"}))
        except ConfigError:
            judge = answerer
        questions = load_questions(REPO_ROOT / "evals" / "questions.jsonl")[:limit]
        with SessionLocal() as session:
            store = PgVectorStore(session)
            evaluation = evaluate_answers(
                questions,
                lambda q, roles: answer_question(
                    q,
                    roles,
                    embedder=embedder,
                    store=store,
                    chat=answerer,
                    limit=settings.retrieval_limit,
                    min_score=settings.min_retrieval_score,
                ),
                judge,
                delay_seconds=delay,
                progress=lambda line: print(f"  {line}", flush=True),
            )
    except (ConfigError, ProviderError, AnswerError) as error:
        print(f"Evaluation stopped: {error}")
        return 1

    results = evaluation.results
    leaks = [
        r
        for r in results
        if r.verdict == "should_have_refused" and r.expected.startswith("Refuse: restricted")
    ]
    median, p95 = evaluation.latency_ms()
    print(f"\nAnswerable questions: {evaluation.answerable}")
    print(
        f"  Answer accuracy:      {_percent(evaluation.answers_correct, evaluation.answerable)}   target: 90%+"
    )
    print(
        f"  Citation correctness: {_percent(evaluation.citations_correct, evaluation.citation_checked)}   target: 95%+"
    )
    print(f"Questions that must be refused: {evaluation.refusal_cases}")
    print(
        f"  Correctly refused:    {_percent(evaluation.refusals_correct, evaluation.refusal_cases)}   target: 100%"
    )
    print(f"Answers given to restricted questions: {len(leaks)}   target: 0")
    print(f"Latency per question: median {median:.0f} ms, 95th percentile {p95:.0f} ms")
    print(
        f"Tokens: {sum(r.input_tokens or 0 for r in results)} in, {sum(r.output_tokens or 0 for r in results)} out"
    )
    failures = [r for r in results if r.verdict != "pass"]
    for r in failures:
        print(
            f"\n  {r.id} [{r.verdict}] ({r.role}) {r.question}\n    expected: {r.expected}\n    got: [{r.status}] {r.answer}"
        )
        if r.judge_reason:
            print(f"    judge: {r.judge_reason}")
    out = (
        Path(output_path)
        if output_path
        else REPO_ROOT / "evals" / "results" / "latest-answers.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8")
    print(f"\nDetails saved to {out}")
    return 0


def run_eval_workflows(args: list[str]) -> int:
    """Measure labeled leave, ticket and access draft extraction without creating requests."""
    delay, output_path, rest = ROUTING_DELAY, None, list(args)
    try:
        while rest:
            flag, value = rest.pop(0), rest.pop(0)
            if flag == "--delay":
                delay = float(value)
            elif flag == "--output":
                output_path = value
            else:
                raise ValueError(flag)
    except (ValueError, IndexError):
        print(USAGE)
        return 2

    try:
        model = build_chat_model(settings)
        cases = load_questions(REPO_ROOT / "evals" / "workflows.jsonl")

        def extract(case: dict) -> dict | None:
            workflow = case["workflow"]
            if workflow == "leave":
                return extract_leave_draft(
                    model,
                    message=case["message"],
                    draft=case.get("draft"),
                    today=date.fromisoformat(case["today"]),
                )
            if workflow == "ticket":
                return extract_ticket_draft(model, message=case["message"], draft=case.get("draft"))
            if workflow == "access":
                return extract_access_draft(model, message=case["message"], draft=case.get("draft"))
            raise ValueError(f"Unknown workflow in evaluation dataset: {workflow}")

        scores = evaluate_workflow_extraction(cases, extract, delay_seconds=delay)
    except (ConfigError, ProviderError, AnswerError, ValueError) as error:
        print(f"Evaluation stopped: {error}")
        return 1

    print(f"Workflow extraction cases: {scores.cases}")
    print(f"Case accuracy: {scores.passed}/{scores.cases} = {scores.accuracy:.1%}")
    print(
        f"Field accuracy: {scores.correct_fields}/{scores.checked_fields} = "
        f"{scores.field_accuracy:.1%}"
    )
    for failure in scores.failures:
        print(f"  failed: {failure}")
    out = (
        Path(output_path)
        if output_path
        else REPO_ROOT / "evals" / "results" / "latest-workflows.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(asdict(scores), indent=2), encoding="utf-8")
    print(f"Details saved to {out}")
    return 0


def run_eval_routing() -> int:
    """Check the supervisor on the labelled messages in evals/routing.jsonl (one model call each)."""
    try:
        model = build_chat_model(settings)
        cases = load_questions(REPO_ROOT / "evals" / "routing.jsonl")
        scores = evaluate_routing(
            cases,
            lambda message, task: route_message(model, message, task),
            delay_seconds=ROUTING_DELAY,
        )
    except (ConfigError, ProviderError) as error:
        print(f"Evaluation stopped: {error}")
        return 1
    print(f"Routing accuracy: {_percent(scores.correct, scores.total)}   target: 95%+")
    for line in scores.wrong:
        print(f"  wrong: {line}")
    return 0


def run_eval_compare(args: list[str]) -> int:
    """P4.4: supervisor against a single agent. Roughly 150 free-tier calls by default."""
    delay, count, rest = 3.0, 10, list(args)
    try:
        while rest:
            flag, value = rest.pop(0), rest.pop(0)
            if flag == "--delay":
                delay = float(value)
            elif flag == "--questions":
                count = int(value)
            else:
                raise ValueError(flag)
    except (ValueError, IndexError):
        print(USAGE)
        return 2
    try:
        # One provider only, so a fallback to another model cannot skew the comparison.
        first = settings.chat_providers.split(",")[0].strip()
        model = build_chat_model(settings.model_copy(update={"chat_providers": first}))
        try:
            judge = build_chat_model(settings.model_copy(update={"chat_providers": "groq"}))
        except ConfigError:
            judge = model
        embedder = build_embedder(settings)
        cases = load_questions(REPO_ROOT / "evals" / "routing.jsonl")
        questions = load_questions(REPO_ROOT / "evals" / "questions.jsonl")
        answerable = [q for q in questions if q["source"] is not None]
        sample = answerable[:: max(1, len(answerable) // count)][:count] if count else []
        with SessionLocal() as session:
            store = PgVectorStore(session)
            result = compare(
                cases,
                sample,
                chat=model,
                answer_fn=lambda query, roles, chat: answer_question(
                    query,
                    roles,
                    embedder=embedder,
                    store=store,
                    chat=chat,
                    limit=settings.retrieval_limit,
                    min_score=settings.min_retrieval_score,
                ),
                judge=judge,
                today=clock.today(),
                delay_seconds=delay,
                progress=lambda line: print(f"  {line}", flush=True),
            )
    except (ConfigError, ProviderError) as error:
        print(f"Evaluation stopped: {error}")
        return 1
    print(f"\nModel: {first}")
    for name, s in result.scores.items():
        print(f"\n{name}")
        print(f"  Routing accuracy: {_percent(s.routed_correct, s.routed)}")
        print(f"  Policy answers:   {_percent(s.answered_correct, s.answered)}")
        print(f"  Model calls {s.calls}, tokens {s.input_tokens} in / {s.output_tokens} out")
        print(f"  Median model latency per message: {s.median_latency_ms:.0f} ms")
        for line in s.wrong:
            print(f"    wrong {line}")
    for line in result.skipped:
        print(f"Skipped for both: {line}")
    out = REPO_ROOT / "evals" / "results" / "latest-comparison.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(asdict(result), indent=2), encoding="utf-8")
    print(f"\nDetails saved to {out.relative_to(REPO_ROOT)}")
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
    simple = {
        "seed": run_seed,
        "smoke": run_smoke,
        "eval-retrieval": run_eval_retrieval,
        "eval-routing": run_eval_routing,
    }
    with_args = {
        "ingest": run_ingest,
        "create-admin": run_create_admin,
        "eval-compare": run_eval_compare,
        "search": run_search,
        "ask": run_ask,
        "eval-answers": run_eval_answers,
        "eval-workflows": run_eval_workflows,
    }
    command, args = (argv[0], argv[1:]) if argv else ("", [])
    if command in simple and not args:
        return simple[command]()
    if command in with_args:
        return with_args[command](args)
    print(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
