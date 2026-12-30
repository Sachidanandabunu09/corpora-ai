import json
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError, ProgrammingError, SQLAlchemyError

from app.api import health
from app.core import telemetry
from app.main import app


def capture_database_events(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, dict]]:
    events: list[tuple[int, dict]] = []
    monkeypatch.setattr(
        telemetry._LOGGER,
        "log",
        lambda level, message: events.append((level, json.loads(message))),
    )
    return events


def database_failure_event(events: list[tuple[int, dict]]) -> dict:
    level, event = next(
        (level, event) for level, event in events if event["event"] == "readiness.database_failed"
    )
    assert level == logging.ERROR
    return event


def test_health() -> None:
    response = TestClient(app).get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_readiness_checks_database_and_model_configuration(monkeypatch) -> None:
    monkeypatch.setattr(health, "build_chat_model", lambda: object())
    monkeypatch.setattr(health, "build_embedder", lambda: object())

    response = TestClient(app).get("/api/v1/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_readiness_fails_closed_when_database_is_unavailable(monkeypatch) -> None:
    class UnavailableDatabase:
        def connect(self):
            raise SQLAlchemyError("offline")

    monkeypatch.setattr(health, "engine", UnavailableDatabase())

    response = TestClient(app).get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_readiness_logs_safe_diagnostic_for_authentication_failure(monkeypatch) -> None:
    private_message = (
        "password authentication failed for user secret-user "
        "postgresql://secret-user:synthetic-password@db.example/prod"
        "?sslmode=require&api_key=synthetic-api-key"
    )

    class InvalidPassword(Exception):
        sqlstate = "28P01"

    class AuthenticationFailureDatabase:
        def connect(self):
            raise OperationalError("SELECT 1", {}, InvalidPassword(private_message))

    events = capture_database_events(monkeypatch)
    monkeypatch.setattr(health, "engine", AuthenticationFailureDatabase())

    response = TestClient(app).get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    event = database_failure_event(events)
    assert event["stage"] == "database"
    assert event["error_type"] == "OperationalError"
    assert event["dbapi_error_type"] == "InvalidPassword"
    assert event["sqlstate"] == "28P01"
    serialized = json.dumps(event)
    for sensitive in (
        private_message,
        "secret-user",
        "synthetic-password",
        "synthetic-api-key",
        "postgresql://",
        "sslmode",
    ):
        assert sensitive not in serialized


def test_readiness_logs_safe_diagnostic_for_connection_failure(monkeypatch) -> None:
    private_message = (
        "connection failed postgresql://secret-user:synthetic-password@db.example/prod"
        "?sslmode=require&api_key=synthetic-api-key"
    )

    class ConnectionFailed(Exception):
        pgcode = "08006"

    class ConnectionFailureDatabase:
        def connect(self):
            raise OperationalError(None, None, ConnectionFailed(private_message))

    events = capture_database_events(monkeypatch)
    monkeypatch.setattr(health, "engine", ConnectionFailureDatabase())

    response = TestClient(app).get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    event = database_failure_event(events)
    assert event["stage"] == "database"
    assert event["error_type"] == "OperationalError"
    assert event["dbapi_error_type"] == "ConnectionFailed"
    assert event["sqlstate"] == "08006"
    serialized = json.dumps(event)
    for sensitive in (
        private_message,
        "secret-user",
        "synthetic-password",
        "synthetic-api-key",
        "postgresql://",
        "sslmode",
    ):
        assert sensitive not in serialized


def test_readiness_logs_safe_diagnostic_for_missing_alembic_version_table(
    monkeypatch,
) -> None:
    private_message = (
        'relation "alembic_version" does not exist '
        "postgresql://secret-user:synthetic-password@db.example/prod"
        "?sslmode=require&api_key=synthetic-api-key"
    )

    class UndefinedTable(Exception):
        sqlstate = "42P01"

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement):
            if "alembic_version" in str(statement):
                raise ProgrammingError(str(statement), {}, UndefinedTable(private_message))
            return object()

    class MissingVersionDatabase:
        def connect(self):
            return Connection()

    events = capture_database_events(monkeypatch)
    monkeypatch.setattr(health, "engine", MissingVersionDatabase())

    response = TestClient(app).get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    event = database_failure_event(events)
    assert event["stage"] == "database"
    assert event["error_type"] == "ProgrammingError"
    assert event["dbapi_error_type"] == "UndefinedTable"
    assert event["sqlstate"] == "42P01"
    serialized = json.dumps(event)
    for sensitive in (
        private_message,
        "alembic_version",
        "secret-user",
        "synthetic-password",
        "synthetic-api-key",
        "postgresql://",
        "sslmode",
    ):
        assert sensitive not in serialized


def test_readiness_fails_closed_when_model_configuration_is_missing(monkeypatch) -> None:
    def missing_model():
        raise health.ConfigError("not configured")

    monkeypatch.setattr(health, "build_chat_model", missing_model)

    response = TestClient(app).get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_readiness_fails_closed_when_database_migrations_are_behind(monkeypatch) -> None:
    class Result:
        def scalars(self):
            return self

        def all(self):
            return ["0005"]

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, _statement):
            return Result()

    class StaleDatabase:
        def connect(self):
            return Connection()

    monkeypatch.setattr(health, "engine", StaleDatabase())
    monkeypatch.setattr(health, "_migration_head", lambda: "0006")
    monkeypatch.setattr(health, "build_chat_model", lambda: object())
    monkeypatch.setattr(health, "build_embedder", lambda: object())

    response = TestClient(app).get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
