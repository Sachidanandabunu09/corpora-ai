from app.adapters.db.models import Base


def test_schema_has_phase_1_tables() -> None:
    assert {"users", "user_roles", "leave_requests", "audit_logs"} <= set(Base.metadata.tables)
