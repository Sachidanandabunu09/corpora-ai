import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db.models import LeaveBalance, User, UserRole
from app.core.security import hash_password

SEED_DIR = Path(__file__).resolve().parents[4] / "data" / "seed"
MIN_PASSWORD_LENGTH = 12


def seed(session: Session, password: str, seed_dir: Path = SEED_DIR) -> None:
    """Insert or update the sample users, roles and leave balances. Safe to run again."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The seed password must be at least {MIN_PASSWORD_LENGTH} characters")
    users = json.loads((seed_dir / "users.json").read_text(encoding="utf-8"))
    balances = json.loads((seed_dir / "leave_balances.json").read_text(encoding="utf-8"))
    password_hash = hash_password(password)

    by_email: dict[str, User] = {}
    for entry in users:
        user = session.scalar(select(User).where(User.email == entry["email"]))
        if user is None:
            user = User(email=entry["email"])
            session.add(user)
        user.password_hash = password_hash
        user.full_name = entry["full_name"]
        user.department = entry["department"]
        by_email[entry["email"]] = user
    session.flush()

    for entry in users:
        user = by_email[entry["email"]]
        manager = by_email.get(entry["manager_email"]) if entry["manager_email"] else None
        user.manager_id = manager.id if manager else None
        existing = set(session.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
        for role in set(entry["roles"]) - existing:
            session.add(UserRole(user_id=user.id, role=role))

    for entry in balances:
        user = by_email[entry["email"]]
        balance = session.scalar(
            select(LeaveBalance).where(
                LeaveBalance.user_id == user.id,
                LeaveBalance.leave_type == entry["leave_type"],
                LeaveBalance.year == entry["year"],
            )
        )
        if balance is None:
            session.add(
                LeaveBalance(
                    user_id=user.id,
                    leave_type=entry["leave_type"],
                    year=entry["year"],
                    total_days=entry["total_days"],
                    used_days=entry["used_days"],
                )
            )
    session.commit()
