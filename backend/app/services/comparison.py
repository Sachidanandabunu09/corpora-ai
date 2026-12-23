"""P4.4: the supervisor design against a single agent with all the tools.

Both designs see the same messages. For each one we count the model calls needed to reach
the point of acting: the supervisor routes and then, for leave and tickets, extracts the
details; the single agent does both in one call. Policy questions then go through the same
retrieval and answering code, and a judge grades the answers.
"""

import json
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date

from app.agents.access_graph import EXTRACT_PROMPT as ACCESS_PROMPT
from app.agents.leave_graph import EXTRACT_PROMPT as LEAVE_PROMPT
from app.agents.single_agent import TOOL_ROUTES, choose_tool
from app.agents.supervisor import route_message
from app.agents.ticket_graph import EXTRACT_PROMPT as TICKET_PROMPT
from app.domain.answering import Answer, AnswerError
from app.domain.ports import ChatMessage, ChatModel, ChatResult, ProviderError
from app.services.evaluation import ROLE_SETS, judge_answer

DESIGNS = ("supervisor", "single agent")


class Meter:
    """Wraps a chat model and adds up what it costs."""

    def __init__(self, chat: ChatModel) -> None:
        self.chat = chat
        self.reset()

    def reset(self) -> None:
        self.calls = self.input_tokens = self.output_tokens = self.latency_ms = 0

    def generate(
        self, messages: Sequence[ChatMessage], *, temperature: float = 0.0, max_tokens: int = 2048
    ) -> ChatResult:
        result = self.chat.generate(messages, temperature=temperature, max_tokens=max_tokens)
        self.calls += 1
        self.input_tokens += result.input_tokens or 0
        self.output_tokens += result.output_tokens or 0
        self.latency_ms += result.latency_ms
        return result


@dataclass
class DesignScores:
    routed: int = 0
    routed_correct: int = 0
    answered: int = 0
    answered_correct: int = 0
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latencies: list[int] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)

    @property
    def median_latency_ms(self) -> float:
        return statistics.median(self.latencies) if self.latencies else 0.0

    def add_cost(self, meter: Meter) -> None:
        self.calls += meter.calls
        self.input_tokens += meter.input_tokens
        self.output_tokens += meter.output_tokens
        self.latencies.append(meter.latency_ms)


@dataclass
class Comparison:
    scores: dict[str, DesignScores]
    skipped: list[str] = field(default_factory=list)  # provider failures, left out for both


def _supervisor(meter: Meter, message: str, task: str | None, today: date) -> tuple[str, str]:
    """(route, search query). Makes the same model calls the live system would."""
    route = route_message(meter, message, task)
    prompts = {
        "leave_request": LEAVE_PROMPT,
        "ticket_create": TICKET_PROMPT,
        "access_request": ACCESS_PROMPT,
    }
    prompt = prompts.get(route)
    if prompt:
        payload = {"draft": {}, "message": message}
        if route == "leave_request":
            payload |= {"today": today.isoformat(), "weekday": today.strftime("%A")}
        meter.generate(
            [ChatMessage("system", prompt), ChatMessage("user", json.dumps(payload))],
            temperature=0.0,
            max_tokens=512,
        )
    return route, message


def _single(meter: Meter, message: str, task: str | None, today: date) -> tuple[str, str]:
    tool, arguments = choose_tool(meter, message, task, today)
    query = arguments.get("query")
    return TOOL_ROUTES[tool], query if isinstance(query, str) and query.strip() else message


def compare(
    routing_cases: list[dict],
    questions: list[dict],
    *,
    chat: ChatModel,
    answer_fn: Callable[[str, list[str], ChatModel], Answer],
    judge: ChatModel,
    today: date,
    delay_seconds: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda line: None,
) -> Comparison:
    designs = dict(zip(DESIGNS, (_supervisor, _single), strict=True))
    result = Comparison({name: DesignScores() for name in DESIGNS})
    items = [("route", c) for c in routing_cases] + [("answer", q) for q in questions]
    for index, (kind, item) in enumerate(items):
        measured = {}
        try:
            for name, design in designs.items():
                if delay_seconds:
                    sleep(delay_seconds)
                meter = Meter(chat)
                text = item["message"] if kind == "route" else item["question"]
                route, query = design(meter, text, item.get("active_task"), today)
                correct = None
                if kind == "route":
                    correct = route == item["expected"]
                else:
                    correct = False
                    if route == "knowledge":
                        answer = answer_fn(query, ROLE_SETS[item["role"]], meter)
                        if answer.status == "answered":
                            correct, _ = judge_answer(judge, text, item["expected"], answer.text)
                measured[name] = (meter, route, correct)
        except (ProviderError, AnswerError) as error:
            result.skipped.append(f"{item['id']}: {error}"[:160])
            continue
        for name, (meter, route, correct) in measured.items():
            scores = result.scores[name]
            scores.add_cost(meter)
            if kind == "route":
                scores.routed += 1
                scores.routed_correct += correct
            else:
                scores.answered += 1
                scores.answered_correct += correct
            if not correct:
                scores.wrong.append(f"{item['id']}: went to {route}")
        progress(f"{index + 1}/{len(items)} {item['id']}")
    return result
