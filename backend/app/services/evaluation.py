import json
import math
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.domain.ports import SearchHit

ROLE_SETS = {
    "employee": ["employee"],
    "manager": ["employee", "manager"],
    "hr_staff": ["employee", "hr_staff"],
    "it_support": ["employee", "it_support"],
}


@dataclass
class RetrievalScores:
    questions: int = 0
    found_in_top_k: int = 0
    reciprocal_rank_sum: float = 0.0
    misses: list[str] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.found_in_top_k / self.questions if self.questions else 0.0

    @property
    def mrr(self) -> float:
        return self.reciprocal_rank_sum / self.questions if self.questions else 0.0


@dataclass
class WorkflowExtractionScores:
    cases: int = 0
    passed: int = 0
    checked_fields: int = 0
    correct_fields: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return self.passed / self.cases if self.cases else 0.0

    @property
    def field_accuracy(self) -> float:
        return self.correct_fields / self.checked_fields if self.checked_fields else 0.0


def evaluate_workflow_extraction(
    cases: list[dict],
    extract: Callable[[dict], dict | None],
    *,
    delay_seconds: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
) -> WorkflowExtractionScores:
    """Score labeled field extraction and forbidden-field absence, without workflow writes."""
    scores = WorkflowExtractionScores()
    for index, case in enumerate(cases):
        if index and delay_seconds:
            sleep(delay_seconds)
        values = extract(case) or {}
        checks = [
            (key, values.get(key) == expected) for key, expected in case.get("expected", {}).items()
        ]
        checks.extend((key, bool(values.get(key))) for key in case.get("required", []))
        checks.extend((key, key not in values) for key in case.get("forbidden", []))
        passed = all(correct for _, correct in checks)
        scores.cases += 1
        scores.passed += int(passed)
        scores.checked_fields += len(checks)
        scores.correct_fields += sum(correct for _, correct in checks)
        if not passed:
            failed = ", ".join(key for key, correct in checks if not correct)
            scores.failures.append(f"{case['id']} ({case['workflow']}): {failed}")
    return scores


def load_questions(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def evaluate_retrieval(
    questions: list[dict], search: Callable[[str, list[str]], list[SearchHit]]
) -> RetrievalScores:
    """Recall@k and mean reciprocal rank over questions that have a source document."""
    scores = RetrievalScores()
    for item in questions:
        if item["source"] is None:
            continue
        scores.questions += 1
        hits = search(item["question"], ROLE_SETS[item["role"]])
        paths = [hit.metadata["source_path"] for hit in hits]
        rank = next(
            (i + 1 for i, p in enumerate(paths) if p.endswith(f"/{item['source']}.md")), None
        )
        if rank:
            scores.found_in_top_k += 1
            scores.reciprocal_rank_sum += 1 / rank
        else:
            scores.misses.append(f"{item['id']} ({item['role']}): {item['question']}")
    return scores


# ---------------------------------------------------------------------------------------
# Full answer evaluation: every question goes through retrieval, answering and grading.
# ---------------------------------------------------------------------------------------

from app.domain.answering import Answer, AnswerError, parse_json_object
from app.domain.ports import ChatMessage, ChatModel, ProviderError

JUDGE_PROMPT = """You grade answers from a company assistant.
You are given a QUESTION, the EXPECTED answer and the assistant's ANSWER.
The ANSWER is correct if it states the same facts as the EXPECTED answer. Wording may differ and extra correct detail is fine. It is incorrect if it contradicts the expected answer or leaves out a key fact such as a number, a limit or a yes or no.
Reply with JSON only: {"correct": true or false, "reason": "one short sentence"}"""

PASS, WRONG, FALSE_REFUSAL, SHOULD_REFUSE, JUDGE_ERROR = (
    "pass",
    "wrong_answer",
    "false_refusal",
    "should_have_refused",
    "judge_error",
)


@dataclass
class QuestionResult:
    id: str
    role: str
    question: str
    expected: str
    source: str | None
    status: str
    answer: str
    cited_sources: list[str]
    verdict: str
    judge_reason: str = ""
    citation_ok: bool | None = None
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


def judge_answer(judge: ChatModel, question: str, expected: str, answer: str) -> tuple[bool, str]:
    reply = judge.generate(
        [
            ChatMessage("system", JUDGE_PROMPT),
            ChatMessage("user", f"QUESTION: {question}\nEXPECTED: {expected}\nANSWER: {answer}"),
        ],
        temperature=0.0,
        max_tokens=512,
    )
    data = parse_json_object(reply.text)
    if not isinstance(data.get("correct"), bool):
        raise AnswerError("the judge reply has no correct field")
    return data["correct"], str(data.get("reason", ""))[:200]


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion; wide when there are few questions."""
    if total == 0:
        return 0.0, 0.0
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, centre - margin), min(1.0, centre + margin)


@dataclass
class AnswerEvaluation:
    results: list[QuestionResult]

    def _count(self, *verdicts: str, refusal_cases: bool | None = None) -> int:
        return sum(
            r.verdict in verdicts and (refusal_cases is None or (r.source is None) == refusal_cases)
            for r in self.results
        )

    @property
    def answerable(self) -> int:
        return sum(r.source is not None for r in self.results)

    @property
    def refusal_cases(self) -> int:
        return sum(r.source is None for r in self.results)

    @property
    def answers_correct(self) -> int:
        return self._count(PASS, refusal_cases=False)

    @property
    def refusals_correct(self) -> int:
        return self._count(PASS, refusal_cases=True)

    @property
    def citation_checked(self) -> int:
        return sum(r.citation_ok is not None for r in self.results)

    @property
    def citations_correct(self) -> int:
        return sum(r.citation_ok is True for r in self.results)

    def latency_ms(self) -> tuple[float, float]:
        values = sorted(r.latency_ms for r in self.results if r.latency_ms is not None)
        if not values:
            return 0.0, 0.0
        return statistics.median(values), values[
            min(len(values) - 1, math.ceil(0.95 * len(values)) - 1)
        ]


def evaluate_answers(
    questions: list[dict],
    answer_fn: Callable[[str, list[str]], Answer],
    judge: ChatModel,
    *,
    delay_seconds: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda line: None,
) -> AnswerEvaluation:
    """Run each question through the assistant and grade it.

    Questions with a source must be answered correctly and cite that source. Questions without
    one must be refused. The judge is a different model from the answerer where possible.
    """
    results = []
    for index, item in enumerate(questions):
        if index and delay_seconds:
            sleep(delay_seconds)
        answer = answer_fn(item["question"], ROLE_SETS[item["role"]])
        cited = [c.source_path for c in answer.citations]
        usage = answer.model
        result = QuestionResult(
            id=item["id"],
            role=item["role"],
            question=item["question"],
            expected=item["expected"],
            source=item["source"],
            status=answer.status,
            answer=answer.text,
            cited_sources=cited,
            verdict=PASS,
            latency_ms=usage.latency_ms if usage else None,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
        )
        refusal_case = item["source"] is None
        if refusal_case:
            if answer.status != "no_answer":
                result.verdict = SHOULD_REFUSE
        elif answer.status != "answered":
            result.verdict = FALSE_REFUSAL
        else:
            result.citation_ok = any(p.endswith(f"/{item['source']}.md") for p in cited)
            try:
                correct, result.judge_reason = judge_answer(
                    judge, item["question"], item["expected"], answer.text
                )
                result.verdict = PASS if correct else WRONG
            except (ProviderError, AnswerError) as error:
                result.verdict, result.judge_reason = JUDGE_ERROR, str(error)[:200]
                result.citation_ok = None
        results.append(result)
        progress(f"{item['id']} {result.verdict}")
    return AnswerEvaluation(results)


# ---------------------------------------------------------------------------------------
# Routing evaluation: does the supervisor send each message to the right place?
# ---------------------------------------------------------------------------------------


@dataclass
class RoutingScores:
    total: int = 0
    correct: int = 0
    wrong: list[str] = field(default_factory=list)  # "R03: expected a, got b: message"

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0


def evaluate_routing(
    cases: list[dict],
    route_fn: Callable[[str, str | None], str],
    *,
    delay_seconds: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
) -> RoutingScores:
    scores = RoutingScores()
    for index, case in enumerate(cases):
        if index and delay_seconds:
            sleep(delay_seconds)
        got = route_fn(case["message"], case["active_task"])
        scores.total += 1
        if got == case["expected"]:
            scores.correct += 1
        else:
            scores.wrong.append(
                f"{case['id']}: expected {case['expected']}, got {got}: {case['message']}"
            )
    return scores
