import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.db.models import LeaveBalance, User, UserRole
from app.adapters.db.seed import seed


@pytest.mark.usefixtures("seeded")
def test_seed_loads_users_roles_managers_and_balances(session: Session) -> None:
    assert session.scalar(select(func.count()).select_from(User)) == 7
    assert session.scalar(select(func.count()).select_from(LeaveBalance)) == 42
    neha = session.scalar(select(User).where(User.email == "neha@nexora.example"))
    vikram = session.scalar(select(User).where(User.email == "vikram@nexora.example"))
    assert neha.manager_id == vikram.id
    roles = session.scalars(select(UserRole.role).where(UserRole.user_id == vikram.id))
    assert set(roles) == {"employee", "manager"}


@pytest.mark.usefixtures("seeded")
def test_seed_can_run_twice(session: Session) -> None:
    seed(session, "another-long-password")

    assert session.scalar(select(func.count()).select_from(User)) == 7
    assert session.scalar(select(func.count()).select_from(UserRole)) == 12


def test_seed_rejects_a_short_password(session: Session) -> None:
    with pytest.raises(ValueError, match="at least"):
        seed(session, "short")


def test_reseeding_resets_sample_passwords(client: TestClient, session: Session) -> None:
    def status(password: str) -> int:
        body = {"email": "neha@nexora.example", "password": password}
        return client.post("/api/v1/auth/login", json=body).status_code

    seed(session, "first-long-password")
    seed(session, "second-long-password")

    assert status("second-long-password") == 200
    assert status("first-long-password") == 401
