"""P4.4: the single-agent baseline and the comparison arithmetic."""

import json
from datetime import date

from app.agents.single_agent import TOOL_ROUTES, choose_tool
from app.domain.ports import ProviderError
from app.domain.routing import ROUTES
from app.services.comparison import compare
from tests.test_answering import StubChat

TODAY = date(2027, 1, 4)


def test_every_route_has_a_tool_and_bad_replies_are_safe() -> None:
    assert sorted(TOOL_ROUTES.values()) == sorted(ROUTES)
    assert choose_tool(StubChat("nope", '{"tool": "drop_tables"}'), "x", None, TODAY) == (
        "reply",
        {},
    )


def test_both_designs_are_scored_on_the_same_cases() -> None:
    cases = [{"id": "R1", "message": "balance?", "active_task": None, "expected": "leave_balance"}]
    model = StubChat(json.dumps({"route": "leave_balance"}), '{"tool": "get_ticket_status"}')

    result = compare(
        cases,
        [],
        chat=model,
        answer_fn=lambda *a: None,
        judge=model,
        today=TODAY,
    )

    assert result.scores["supervisor"].routed_correct == 1
    assert result.scores["single agent"].routed_correct == 0
    assert result.scores["single agent"].calls == 1


def test_a_provider_failure_drops_the_case_for_both_designs() -> None:
    cases = [{"id": "R1", "message": "hi", "active_task": None, "expected": "unclear"}]
    model = StubChat(json.dumps({"route": "unclear"}), ProviderError("x", "down", retryable=True))

    result = compare(cases, [], chat=model, answer_fn=lambda *a: None, judge=model, today=TODAY)

    assert result.scores["supervisor"].routed == result.scores["single agent"].routed == 0
    assert len(result.skipped) == 1
