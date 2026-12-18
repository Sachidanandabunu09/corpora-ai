"""Command line tasks. Load the sample data: uv run python -m app.cli seed"""

import sys

from app.adapters.db.seed import seed
from app.adapters.db.session import SessionLocal
from app.core.config import settings


def main(argv: list[str]) -> int:
    if argv != ["seed"]:
        print("Usage: python -m app.cli seed")
        return 2
    if settings.environment == "production":
        print("Refusing to load sample users into a production environment.")
        return 1
    if not settings.seed_password:
        print("Set SEED_PASSWORD in backend/.env (at least 12 characters) and run again.")
        return 1
    with SessionLocal() as session:
        seed(session, settings.seed_password)
    print("Seeded sample users and leave balances.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
