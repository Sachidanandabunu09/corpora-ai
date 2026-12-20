from datetime import UTC, date, datetime


def today() -> date:
    """Today's date in UTC. Tests replace this to fix the date."""
    return datetime.now(UTC).date()
