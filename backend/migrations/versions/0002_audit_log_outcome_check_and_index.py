"""audit log: outcome check, time index and append-only protection

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_audit_logs_outcome", "audit_logs", "outcome IN ('success', 'denied', 'failure')"
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"], unique=False)
    op.execute(
        """
        CREATE FUNCTION audit_logs_block_changes() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_append_only
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION audit_logs_block_changes()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_logs_append_only ON audit_logs")
    op.execute("DROP FUNCTION audit_logs_block_changes()")
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_constraint("ck_audit_logs_outcome", "audit_logs", type_="check")
