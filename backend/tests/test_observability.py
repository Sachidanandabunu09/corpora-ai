import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.api.providers import get_chat_model, get_checkpointer, get_embedder
from app.core import telemetry
from app.core.request_context import RequestIdMiddleware
from app.domain.ports import ProviderError
from app.main import app
from tests.fakes import FakeEmbedder
from tests.test_answering import StubChat
from tests.test_auth import auth


def capture_events(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    events: list[dict] = []
    monkeypatch.setattr(
        telemetry._LOGGER,
        "log",
        lambda _level, message: events.append(json.loads(message)),
    )
    return events


def test_request_logs_are_structured_correlated_and_exclude_query_data(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = capture_events(monkeypatch)
    request_id = "security-test-123"
    private_marker = "synthetic-private-query-marker"

    response = client.get(
        f"/api/v1/health?q={private_marker}", headers={"X-Request-ID": request_id}
    )

    assert response.status_code == 200
    event = next(item for item in events if item["event"] == "http.request")
    assert event["request_id"] == request_id
    assert event["method"] == "GET"
    assert event["route"] == "/health"
    assert event["status_code"] == 200
    assert isinstance(event["duration_ms"], int)
    assert private_marker not in json.dumps(event)


def test_unhandled_request_errors_are_logged_without_exception_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = capture_events(monkeypatch)
    private_marker = "synthetic-private-error-message"
    isolated = FastAPI()
    isolated.add_middleware(RequestIdMiddleware)

    @isolated.get("/boom")
    def boom() -> None:
        raise RuntimeError(private_marker)

    client = TestClient(isolated, raise_server_exceptions=False)
    response = client.get("/boom", headers={"X-Request-ID": "error-telemetry-001"})

    assert response.status_code == 500
    event = next(item for item in events if item["event"] == "http.request.error")
    assert event["request_id"] == "error-telemetry-001"
    assert event["method"] == "GET" and event["status_code"] == 500
    assert event["error_type"] == "RuntimeError"
    assert isinstance(event["duration_ms"], int)
    assert private_marker not in json.dumps(event)


@pytest.mark.usefixtures("seeded")
def test_chat_logs_correlate_request_and_conversation_without_message_content(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = capture_events(monkeypatch)
    saver = InMemorySaver()
    app.dependency_overrides[get_chat_model] = lambda: StubChat('{"route":"unclear"}')
    app.dependency_overrides[get_checkpointer] = lambda: saver
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    request_id = "chat-telemetry-001"
    private_marker = "synthetic-private-chat-content"
    try:
        response = client.post(
            "/api/v1/chat",
            json={"message": private_marker},
            headers={**auth(client), "X-Request-ID": request_id},
        )

        assert response.status_code == 200
        event = next(item for item in events if item["event"] == "chat.response")
        assert event["request_id"] == request_id
        assert event["conversation_id"] == response.json()["conversation_id"]
        assert event["route"] == "unclear"
        assert event["status"] == "answered"
        assert private_marker not in json.dumps(event)
        assert (
            client.get(
                f"/api/v1/conversations/{event['conversation_id']}/messages", headers=auth(client)
            ).status_code
            == 200
        )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.usefixtures("seeded")
def test_chat_provider_failure_is_tracked_safely(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = capture_events(monkeypatch)
    saver = InMemorySaver()
    private_marker = "synthetic-private-provider-detail"
    model = StubChat(
        '{"route":"leave_request"}',
        ProviderError("gemini", private_marker, retryable=True),
    )
    app.dependency_overrides[get_chat_model] = lambda: model
    app.dependency_overrides[get_checkpointer] = lambda: saver
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    try:
        response = client.post(
            "/api/v1/chat",
            json={"message": "Please book annual leave next week."},
            headers={**auth(client), "X-Request-ID": "chat-error-001"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    event = next(item for item in events if item["event"] == "chat.provider_error")
    assert event["request_id"] == "chat-error-001"
    assert event["provider"] == "gemini" and event["retryable"] is True
    assert private_marker not in json.dumps(event)
