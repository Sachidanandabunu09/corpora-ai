"""Security regression tests for V1 hardening."""

import json
import uuid
from datetime import UTC, date, datetime
from urllib.parse import quote

import jwt
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.adapters.db.models import AuditLog, Conversation, PendingAction
from app.adapters.db.session import engine
from app.api import chat as chat_module
from app.api.providers import get_chat_model, get_checkpointer, get_embedder
from app.core import clock
from app.core.config import settings
from app.core.security import ALGORITHM, create_access_token, decode_access_token
from app.domain.ports import ProviderError
from app.main import app, create_app
from tests.fakes import FakeEmbedder
from tests.test_answering import StubChat
from tests.test_auth import auth

NEHA, MEERA = "neha@nexora.example", "meera@nexora.example"
TODAY = date(2027, 1, 4)


@pytest.fixture
def ai_deps(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(clock, "today", lambda: TODAY)
    saver = InMemorySaver()

    def install(*replies):
        chat = StubChat(*replies)
        app.dependency_overrides[get_chat_model] = lambda: chat
        app.dependency_overrides[get_checkpointer] = lambda: saver
        app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
        return chat, saver

    yield install
    app.dependency_overrides.clear()


def draft(start="2027-01-11", end="2027-01-13", leave_type="annual") -> str:
    return json.dumps(
        {
            "leave_type": leave_type,
            "start_date": start,
            "end_date": end,
            "reason": None,
        }
    )


def test_access_tokens_carry_issuer_audience_and_unique_id() -> None:
    subject = str(uuid.uuid4())
    token, _ = create_access_token(subject)
    claims = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[ALGORITHM],
        issuer="corpora-ai",
        audience="corpora-ai-web",
    )
    assert claims["sub"] == subject
    assert claims["iss"] == "corpora-ai" and claims["aud"] == "corpora-ai-web"
    assert claims["jti"]

    other, _ = create_access_token(subject)
    assert (
        jwt.decode(other, settings.jwt_secret, algorithms=[ALGORITHM], audience="corpora-ai-web")[
            "jti"
        ]
        != claims["jti"]
    )

    now = int(datetime.now(UTC).timestamp())
    for payload in (
        {"sub": subject, "iat": now, "exp": now + 60},
        {"sub": subject, "iat": now, "exp": now + 60, "iss": "corpora-ai", "aud": "corpora-ai-web"},
    ):
        legacy = jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
        assert decode_access_token(legacy) is None
    assert decode_access_token(token) == subject


def test_security_headers_are_added_to_api_responses() -> None:
    client = TestClient(app)
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in response.headers["permissions-policy"]
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_production_disables_api_docs_and_cors_is_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "environment", "production")
    production_app = create_app()
    assert production_app.docs_url is None
    assert production_app.redoc_url is None
    assert production_app.openapi_url is None

    monkeypatch.setattr(settings, "environment", "local")
    monkeypatch.setattr(settings, "cors_origins", "https://app.example")
    cors_app = create_app()
    response = TestClient(cors_app).get("/api/v1/health", headers={"Origin": "https://app.example"})
    assert response.headers["access-control-allow-origin"] == "https://app.example"


@pytest.mark.usefixtures("seeded")
def test_login_is_rate_limited_after_repeated_failures(client: TestClient) -> None:
    wrong = {"email": NEHA, "password": "not-the-password"}
    for _ in range(10):
        assert client.post("/api/v1/auth/login", json=wrong).status_code == 401
    limited = client.post(
        "/api/v1/auth/login", json={"email": NEHA, "password": "correct-horse-battery"}
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) >= 1
    # A different account is not blocked by the first account's failures.
    other = client.post("/api/v1/auth/login", json=wrong | {"email": MEERA})
    assert other.status_code == 401


@pytest.mark.usefixtures("seeded")
def test_ai_endpoints_are_rate_limited_per_user(
    client: TestClient, ai_deps, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ai_request_limit", 1)
    ai_deps(json.dumps({"route": "unclear"}))
    headers = auth(client, NEHA)
    first = client.post("/api/v1/chat", json={"message": "hello there"}, headers=headers)
    assert first.status_code == 200
    second = client.post("/api/v1/chat", json={"message": "hello again"}, headers=headers)
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limited"
    assert int(second.headers["retry-after"]) >= 1


@pytest.mark.usefixtures("seeded")
def test_unhandled_errors_return_a_generic_message(
    client: TestClient, ai_deps, monkeypatch: pytest.MonkeyPatch
) -> None:
    ai_deps()
    headers = auth(client, NEHA)

    def explode(*_args, **_kwargs):
        raise RuntimeError("internal secret detail")

    monkeypatch.setattr(chat_module, "route_message", explode)
    response = client.post("/api/v1/chat", json={"message": "hello there"}, headers=headers)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret" not in response.text


def test_audit_logs_cannot_be_truncated() -> None:
    with engine.connect() as connection, pytest.raises(DBAPIError):
        connection.execute(text("TRUNCATE audit_logs"))


@pytest.mark.usefixtures("seeded")
def test_audit_pagination_uses_id_to_break_timestamp_ties(
    client: TestClient, session: Session
) -> None:
    headers = auth(client, MEERA)
    moment = datetime(2030, 1, 1, tzinfo=UTC)
    ids = sorted([uuid.uuid4(), uuid.uuid4(), uuid.uuid4()], reverse=True)
    session.add_all(
        AuditLog(
            id=row_id,
            created_at=moment,
            actor_id=None,
            action="test.tie",
            target_type="test",
            outcome="success",
        )
        for row_id in ids
    )
    session.commit()

    first = client.get("/api/v1/audit-logs?limit=2&action=test.tie", headers=headers)
    assert first.status_code == 200
    first_ids = [row["id"] for row in first.json()]
    assert first_ids == [str(ids[0]), str(ids[1])]
    last = first.json()[-1]

    second = client.get(
        "/api/v1/audit-logs"
        f"?limit=2&action=test.tie&before={quote(last['created_at'])}&before_id={last['id']}",
        headers=headers,
    )
    assert second.status_code == 200
    assert [row["id"] for row in second.json()] == [str(ids[2])]
    missing_before = client.get(
        f"/api/v1/audit-logs?limit=2&before_id={last['id']}", headers=headers
    )
    assert missing_before.status_code == 422


@pytest.mark.usefixtures("seeded")
def test_deleting_a_conversation_removes_its_workflow_checkpoint(
    client: TestClient, session: Session, ai_deps, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, saver = ai_deps(draft())
    deleted: list[str] = []
    original = saver.delete_thread

    def spy(thread_id: str) -> None:
        deleted.append(thread_id)
        original(thread_id)

    monkeypatch.setattr(saver, "delete_thread", spy)
    headers = auth(client, NEHA)
    proposal = client.post(
        "/api/v1/leave/assistant",
        json={"message": "Annual leave Mon to Wed next week"},
        headers=headers,
    )
    assert proposal.status_code == 200
    conversation_id = proposal.json()["conversation_id"]
    action = session.scalar(select(PendingAction))
    thread_id = action.params["thread_id"]

    response = client.delete(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert response.status_code == 204
    assert deleted == [thread_id]
    session.expire_all()
    assert session.get(Conversation, uuid.UUID(conversation_id)) is None


@pytest.mark.usefixtures("seeded")
def test_failed_model_calls_do_not_leave_empty_conversations(
    client: TestClient, session: Session, ai_deps
) -> None:
    headers = auth(client, NEHA)
    ai_deps(ProviderError("gemini", "down", retryable=True))
    failed_chat = client.post("/api/v1/chat", json={"message": "hello there"}, headers=headers)
    assert failed_chat.status_code == 503
    session.expire_all()
    assert session.scalar(select(func.count()).select_from(Conversation)) == 0

    ai_deps(ProviderError("gemini", "down", retryable=True))
    failed_assistant = client.post(
        "/api/v1/leave/assistant",
        json={"message": "Annual leave next week"},
        headers=headers,
    )
    assert failed_assistant.status_code == 503
    session.expire_all()
    assert session.scalar(select(func.count()).select_from(Conversation)) == 0


def test_ai_limiter_is_independent_of_login_and_can_be_reset() -> None:
    from app.core.rate_limit import SlidingWindowLimiter

    now = [0.0]
    limiter = SlidingWindowLimiter(clock=lambda: now[0])
    assert limiter.hit("key", 2, 10) is None
    assert limiter.hit("key", 2, 10) is None
    assert limiter.hit("key", 2, 10) == 10
    now[0] = 5.0
    assert limiter.hit("key", 2, 10) == 5
    now[0] = 10.1
    assert limiter.hit("key", 2, 10) is None
    limiter.reset("key")
    assert limiter.hit("key", 2, 10) is None
