from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import DEV_JWT_SECRET, Settings
from tests.conftest import TEST_PASSWORD


def login(client: TestClient, email: str = "neha@nexora.example", password: str = TEST_PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def auth(client: TestClient, email: str = "neha@nexora.example") -> dict[str, str]:
    token = login(client, email).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.usefixtures("seeded")
def test_login_returns_token(client: TestClient) -> None:
    response = login(client)

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert response.json()["expires_in"] == 3600


@pytest.mark.usefixtures("seeded")
def test_login_is_case_insensitive_on_email(client: TestClient) -> None:
    assert login(client, "  Neha@Nexora.Example ").status_code == 200


@pytest.mark.usefixtures("seeded")
def test_wrong_password_and_unknown_email_look_the_same(client: TestClient) -> None:
    wrong_password = login(client, password="wrong")
    unknown_email = login(client, email="nobody@nexora.example")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.json()["error"]["code"] == "invalid_credentials"


@pytest.mark.usefixtures("seeded")
def test_inactive_user_cannot_log_in(client: TestClient, session) -> None:
    from sqlalchemy import update

    from app.adapters.db.models import User

    session.execute(update(User).where(User.email == "neha@nexora.example").values(is_active=False))
    session.commit()

    assert login(client).status_code == 401


@pytest.mark.usefixtures("seeded")
def test_me_returns_profile_and_roles(client: TestClient) -> None:
    response = client.get("/api/v1/me", headers=auth(client, "vikram@nexora.example"))

    assert response.status_code == 200
    assert response.json()["full_name"] == "Vikram Shah"
    assert response.json()["roles"] == ["employee", "manager"]
    assert "password" not in response.text


def test_me_requires_a_token(client: TestClient) -> None:
    response = client.get("/api/v1/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


@pytest.mark.usefixtures("seeded")
def test_tampered_and_expired_tokens_are_rejected(client: TestClient) -> None:
    good = login(client).json()["access_token"]
    subject = jwt.decode(good, options={"verify_signature": False})["sub"]
    expired = jwt.encode(
        {"sub": subject, "exp": datetime.now(UTC) - timedelta(minutes=1)},
        DEV_JWT_SECRET,
        algorithm="HS256",
    )
    forged = jwt.encode(
        {"sub": subject, "exp": datetime.now(UTC) + timedelta(hours=1)},
        "some-other-secret-with-enough-length-0123456789",
        algorithm="HS256",
    )
    unsigned = jwt.encode({"sub": subject}, None, algorithm="none")

    for token in (good[:-3] + "abc", expired, forged, unsigned, "garbage"):
        response = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401


def test_invalid_login_body_uses_the_error_format(client: TestClient) -> None:
    response = client.post("/api/v1/auth/login", json={"email": "a@b.example"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"


def test_production_refuses_the_development_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production", _env_file=None)
    assert Settings(
        environment=" production ",
        jwt_secret="x" * 40,
        database_url="postgresql://app:password@db.example.invalid/corpora",
        gemini_api_key="configured-gemini-key",
        groq_api_key="configured-groq-key",
        _env_file=None,
    )
