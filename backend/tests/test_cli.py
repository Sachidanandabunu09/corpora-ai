import pytest

from app import cli
from tests.fakes import FakeEmbedder


@pytest.fixture(autouse=True)
def fake_embedder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "build_embedder", lambda settings: FakeEmbedder())


def test_ingest_then_search_as_different_users(seeded, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["ingest"]) == 0
    assert "Added 11" in capsys.readouterr().out
    assert cli.main(["ingest"]) == 0
    assert "unchanged 11" in capsys.readouterr().out

    question = "When are salary reviews held? April, 6 months of service"
    assert cli.main(["search", "neha@nexora.example", question]) == 0
    assert "Compensation" not in capsys.readouterr().out
    assert cli.main(["search", "priya@nexora.example", question]) == 0
    assert "Compensation Review Guidelines" in capsys.readouterr().out


def test_search_reports_unknown_users_and_bad_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["search", "nobody@nexora.example", "x"]) == 1
    assert "No user" in capsys.readouterr().out
    assert cli.main(["search", "only-one-argument"]) == 2
    assert cli.main(["ingest", "--bogus"]) == 2
    assert cli.main([]) == 2


def test_eval_retrieval_prints_scores(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["ingest"])
    capsys.readouterr()

    assert cli.main(["eval-retrieval"]) == 0
    output = capsys.readouterr().out
    assert "Recall@5:" in output and "Mean reciprocal rank:" in output
