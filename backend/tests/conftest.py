import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.engine import make_url

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://corpora:corpora@localhost:5433/corpora_test"
)
# Must be set before the application is imported.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.db.session import SessionLocal, engine
from app.core import rate_limit
from app.main import app

TEST_PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    url = make_url(TEST_DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1))
    admin = url.set(database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(admin.replace("+psycopg", ""), autocommit=True) as connection:
        exists = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (url.database,)
        ).fetchone()
        if not exists:
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(url.database)))
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "head")
    yield


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    rate_limit.login_ip_limiter.clear()
    rate_limit.login_account_limiter.clear()
    rate_limit.ai_limiter.clear()
    yield
    with engine.begin() as connection:
        # The test database role is a superuser; replica mode disables the append-only
        # truncate guard for teardown only. Production never runs this statement.
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text(
                "TRUNCATE document_chunks, documents, audit_logs, pending_actions, conversations, access_requests, ticket_events, tickets,"
                " leave_requests, leave_balances, user_roles, users CASCADE"
            )
        )
    rate_limit.login_ip_limiter.clear()
    rate_limit.login_account_limiter.clear()
    rate_limit.ai_limiter.clear()


@pytest.fixture
def session() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def seeded(session: Session) -> None:
    from app.adapters.db.seed import seed

    seed(session, TEST_PASSWORD)
