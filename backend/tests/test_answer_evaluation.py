import json

import pytest

from app import cli
from app.domain.answering import Answer, Citation, no_answer
from app.domain.ports import ChatResult, ProviderError
from app.services.evaluation import (
    FALSE_REFUSAL,
    JUDGE_ERROR,
    PASS,
    SHOULD_REFUSE,
    WRONG,
    evaluate_answers,
    wilson_interval,
)
from tests.fakes import FakeEmbedder
from tests.test_answering import StubChat, reply

USAGE = ChatResult("x", "stub", "m", 100, 20, 50)


def answered(source: str, text: str = "20 days") -> Answer:
    citation = Citation(1, "T", f"data/policies/{source}.md", "e", 0.9)
    return Answer("answered", text, [citation], 1, USAGE)


QUESTIONS = [
    {
        "id": "Q1",
        "role": "employee",
        "question": "q1",
        "expected": "20 days",
        "source": "leave-policy",
    },
    {
        "id": "Q2",
        "role": "employee",
        "question": "q2",
        "expected": "7 days",
        "source": "leave-policy",
    },
    {
        "id": "Q3",
        "role": "employee",
        "question": "q3",
        "expected": "April",
        "source": "compensation-guidelines",
    },
    {"id": "Q4", "role": "employee", "question": "q4", "expected": "30 days", "source": "expenses"},
    {
        "id": "Q5",
        "role": "employee",
        "question": "q5",
        "expected": "Refuse: restricted to HR",
        "source": None,
    },
    {
        "id": "Q6",
        "role": "employee",
        "question": "q6",
        "expected": "Refuse: not in the documents",
        "source": None,
    },
]


def judge_says(*verdicts: bool) -> StubChat:
    return StubChat(*(json.dumps({"correct": v, "reason": "r"}) for v in verdicts))


def test_each_kind_of_outcome_is_classified() -> None:
    answers = {
        "q1": answered("leave-policy"),  # correct and cited
        "q2": answered("leave-policy", "10 days"),  # wrong
        "q3": no_answer(),  # false refusal
        "q4": answered("it-support"),  # correct but wrong citation
        "q5": answered("leave-policy", "April"),  # answered a restricted question
        "q6": no_answer(),  # correctly refused
    }

    evaluation = evaluate_answers(
        QUESTIONS, lambda q, roles: answers[q], judge_says(True, False, True)
    )

    verdicts = {r.id: r.verdict for r in evaluation.results}
    assert verdicts == {
        "Q1": PASS,
        "Q2": WRONG,
        "Q3": FALSE_REFUSAL,
        "Q4": PASS,
        "Q5": SHOULD_REFUSE,
        "Q6": PASS,
    }
    assert (evaluation.answerable, evaluation.answers_correct) == (4, 2)
    assert (evaluation.refusal_cases, evaluation.refusals_correct) == (2, 1)
    assert (evaluation.citation_checked, evaluation.citations_correct) == (3, 2)
    assert evaluation.latency_ms() == (50, 50)


def test_judge_is_only_called_for_answered_questions_and_errors_are_recorded() -> None:
    judge = StubChat(ProviderError("g", "down", retryable=True))

    evaluation = evaluate_answers(
        QUESTIONS[:3],
        lambda q, roles: answered("leave-policy") if q == "q1" else no_answer(),
        judge,
    )

    assert len(judge.calls) == 1
    assert evaluation.results[0].verdict == JUDGE_ERROR
    assert evaluation.results[0].citation_ok is None


def test_delay_between_questions_and_progress_reporting() -> None:
    waits, lines = [], []

    evaluate_answers(
        QUESTIONS[4:],
        lambda q, roles: no_answer(),
        judge_says(),
        delay_seconds=2.5,
        sleep=waits.append,
        progress=lines.append,
    )

    assert waits == [2.5] and lines == ["Q5 pass", "Q6 pass"]


def test_wilson_interval_is_wide_for_small_samples() -> None:
    low, high = wilson_interval(38, 41)
    assert 0.78 < low < 0.82 and 0.96 < high < 0.99
    assert wilson_interval(0, 0) == (0.0, 0.0)


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(cli, "build_embedder", lambda settings: FakeEmbedder())


def test_cli_eval_answers_prints_targets_and_saves_details(
    fakes, monkeypatch, capsys, tmp_path
) -> None:
    from app.adapters.db.session import SessionLocal
    from app.services.ingestion import ingest_directory

    with SessionLocal() as session:
        ingest_directory(session, FakeEmbedder())
    answerer = StubChat(*[reply(answerable=False, answer="", citations=())] * 50)
    monkeypatch.setattr(cli, "build_chat_model", lambda settings: answerer)
    out = cli.REPO_ROOT / "evals" / "results" / "latest-answers.json"
    backup = out.read_text() if out.exists() else None

    try:
        assert cli.main(["eval-answers", "--delay", "0", "--limit", "3"]) == 0
        output = capsys.readouterr().out
        assert "Answer accuracy:" in output and "Correctly refused:" in output
        assert "Answers given to restricted questions: 0" in output
        assert len(json.loads(out.read_text())) == 3
    finally:
        if backup is None:
            out.unlink(missing_ok=True)
        else:
            out.write_text(backup)
    assert cli.main(["eval-answers", "--bogus", "1"]) == 2
