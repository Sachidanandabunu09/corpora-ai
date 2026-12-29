import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import AuditLog
from tests.test_auth import auth, login


def entries(session: Session, action: str) -> list[AuditLog]:
    query = select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.created_at)
    return list(session.scalars(query))


@pytest.mark.usefixtures("seeded")
def test_successful_login_is_logged(client: TestClient, session: Session) -> None:
    login(client)

    (entry,) = entries(session, "auth.login")
    assert entry.outcome == "success"
    assert entry.actor_id is not None


@pytest.mark.usefixtures("seeded")
def test_failed_login_is_logged_without_the_password(client: TestClient, session: Session) -> None:
    login(client, password="my-secret-guess-123")
    login(client, email="nobody@nexora.example")

    known, unknown = entries(session, "auth.login")
    assert known.outcome == unknown.outcome == "failure"
    assert known.actor_id is not None
    assert unknown.actor_id is None
    assert known.details is unknown.details is None
    assert "my-secret-guess-123" not in str([known.details, unknown.details])


@pytest.mark.usefixtures("seeded")
def test_text_that_is_not_an_email_is_not_stored(client: TestClient, session: Session) -> None:
    login(client, email="pasted-password-here")

    (entry,) = entries(session, "auth.login")
    assert entry.details is None


@pytest.mark.usefixtures("seeded")
def test_email_shaped_pasted_password_is_not_stored(client: TestClient, session: Session) -> None:
    pasted_password = "synthetic-audit-marker@example.invalid"
    login(client, email=pasted_password)

    (entry,) = entries(session, "auth.login")
    assert entry.details is None
    assert pasted_password not in str(entry.details)


@pytest.mark.usefixtures("seeded")
def test_denied_requests_are_logged(client: TestClient, session: Session) -> None:
    response = client.get("/api/v1/audit-logs", headers=auth(client, "neha@nexora.example"))

    assert response.status_code == 403
    (entry,) = entries(session, "audit:read")
    assert entry.outcome == "denied"
    assert entry.details == {"roles": ["employee"]}


@pytest.mark.usefixtures("seeded")
def test_admin_can_read_the_log_and_reading_is_logged(client: TestClient, session: Session) -> None:
    login(client)
    headers = auth(client, "meera@nexora.example")

    response = client.get("/api/v1/audit-logs?action=auth.login&outcome=success", headers=headers)

    assert response.status_code == 200
    assert len(response.json()) == 2
    assert entries(session, "audit.read")


@pytest.mark.usefixtures("seeded")
def test_log_is_paged_newest_first(client: TestClient) -> None:
    headers = auth(client, "meera@nexora.example")
    for _ in range(3):
        login(client)

    first = client.get("/api/v1/audit-logs?limit=2", headers=headers).json()
    second = client.get(
        "/api/v1/audit-logs",
        params={"limit": 2, "before": first[-1]["created_at"]},
        headers=headers,
    ).json()

    assert len(first) == 2
    assert first[0]["created_at"] >= first[1]["created_at"]
    assert {e["id"] for e in first}.isdisjoint({e["id"] for e in second})


@pytest.mark.usefixtures("seeded")
def test_entries_cannot_be_changed_or_deleted(client: TestClient, session: Session) -> None:
    login(client)
    (entry,) = entries(session, "auth.login")

    with pytest.raises(DBAPIError, match="append-only"):
        session.execute(update(AuditLog).where(AuditLog.id == entry.id).values(outcome="failure"))
    session.rollback()
    with pytest.raises(DBAPIError, match="append-only"):
        session.execute(delete(AuditLog).where(AuditLog.id == entry.id))
    session.rollback()


def test_secrets_are_removed_from_details(session: Session) -> None:
    audit.record(
        action="test.event",
        outcome=audit.SUCCESS,
        target_type="test",
        details={
            "password": "x",
            "nested": {"API_KEY": "y", "ok": 1},
            "items": [{"token": "z"}],
            "input_tokens": 10,
            "output_tokens": 5,
        },
    )

    (entry,) = entries(session, "test.event")
    assert entry.details == {
        "password": "[removed]",
        "nested": {"API_KEY": "[removed]", "ok": 1},
        "items": [{"token": "[removed]"}],
        "input_tokens": 10,
        "output_tokens": 5,
    }


@pytest.mark.usefixtures("seeded")
def test_request_id_is_returned_and_stored(client: TestClient, session: Session) -> None:
    generated = client.get("/api/v1/health")
    assert len(generated.headers["X-Request-ID"]) == 32

    supplied = uuid.uuid4().hex
    body = {"email": "neha@nexora.example", "password": "wrong"}
    response = client.post("/api/v1/auth/login", json=body, headers={"X-Request-ID": supplied})
    assert response.headers["X-Request-ID"] == supplied
    (entry,) = entries(session, "auth.login")
    assert entry.request_id == supplied

    bad = client.get("/api/v1/health", headers={"X-Request-ID": "bad id\nwith newline"})
    assert bad.headers["X-Request-ID"] != "bad id\nwith newline"
