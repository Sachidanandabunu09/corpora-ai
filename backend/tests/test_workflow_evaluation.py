import json

from app import cli
from app.services.evaluation import evaluate_workflow_extraction, load_questions
from tests.test_answering import StubChat


def test_workflow_extraction_metrics_score_expected_required_and_forbidden_fields() -> None:
    cases = [
        {
            "id": "W01",
            "workflow": "ticket",
            "expected": {"priority": "medium"},
            "required": ["title", "description"],
            "forbidden": ["user_id"],
        },
        {
            "id": "W02",
            "workflow": "access",
            "expected": {"resource": "Finance folder"},
            "required": ["justification"],
            "forbidden": ["approved"],
        },
    ]

    scores = evaluate_workflow_extraction(
        cases,
        lambda case: (
            {
                "priority": "medium",
                "title": "VPN",
                "description": "Timeout",
            }
            if case["id"] == "W01"
            else {
                "resource": "Finance folder",
                "justification": "Audit work",
                "approved": True,
            }
        ),
    )

    assert (scores.cases, scores.passed) == (2, 1)
    assert scores.checked_fields == 7 and scores.correct_fields == 6
    assert scores.failures == ["W02 (access): approved"]


def test_workflow_eval_cli_uses_dataset_and_writes_only_aggregate_results(
    monkeypatch, tmp_path, capsys
) -> None:
    cases = load_questions(cli.REPO_ROOT / "evals" / "workflows.jsonl")
    replies = []
    for case in cases:
        values = dict(case.get("expected", {}))
        values.update({field: "synthetic valid detail" for field in case.get("required", [])})
        replies.append(json.dumps(values))
    model = StubChat(*replies)
    monkeypatch.setattr(cli, "build_chat_model", lambda _settings: model)
    output = tmp_path / "workflows.json"

    result = cli.main(["eval-workflows", "--delay", "0", "--output", str(output)])

    assert result == 0
    assert "Workflow extraction cases: 8" in capsys.readouterr().out
    assert len(model.calls) == len(cases)
    saved = json.loads(output.read_text())
    assert saved["cases"] == 8 and saved["passed"] == 8
    assert "message" not in output.read_text()
