from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api import health
from app.main import app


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
