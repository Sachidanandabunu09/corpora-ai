"""departments and audit truncate protection

Revision ID: 0007
Revises: 0006
Create Date: 2027-01-02
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CANONICAL_DEPARTMENTS = ("management", "engineering", "hr", "it", "administration")


def upgrade() -> None:
    departments = op.create_table(
        "departments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_departments")),
        sa.UniqueConstraint("name", name=op.f("uq_departments_name")),
    )
    op.bulk_insert(
        departments,
        [
            {
                "id": uuid.uuid5(uuid.NAMESPACE_DNS, f"corpora-ai.department.{name}"),
                "name": name,
            }
            for name in CANONICAL_DEPARTMENTS
        ],
    )
    # Existing databases may contain departments outside the canonical roster.
    op.execute(
        """
        INSERT INTO departments (id, name)
        SELECT gen_random_uuid(), name
        FROM (
            SELECT DISTINCT trim(department) AS name FROM users WHERE trim(department) <> ''
            UNION
            SELECT DISTINCT trim(department) AS name FROM documents WHERE trim(department) <> ''
        ) AS existing
        ON CONFLICT (name) DO NOTHING
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_no_truncate
        BEFORE TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_block_changes()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_logs_no_truncate ON audit_logs")
    op.drop_table("departments")
