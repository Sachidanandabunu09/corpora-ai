import uuid
from datetime import date, datetime
from typing import ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    MetaData,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import DateTime

EMBEDDING_DIMENSIONS = 1536


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        }
    )
    type_annotation_map: ClassVar = {
        datetime: DateTime(timezone=True),
        dict: JSONB,
    }


def one_of(column: str, *values: str) -> CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=column)


def user_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("users.id"), index=True)


class Row:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Changing(Row):
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(),
        onupdate=func.now(),
    )


class Department(Row, Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("name"),)

    name: Mapped[str]


class User(Changing, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(unique=True)
    full_name: Mapped[str]
    password_hash: Mapped[str]
    department: Mapped[str]
    designation: Mapped[str | None]
    manager_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"),
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(default=True)


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        one_of("role", "employee", "manager", "hr_staff", "it_support", "system_admin"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"),
        primary_key=True,
    )
    role: Mapped[str] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LeaveBalance(Changing, Base):
    __tablename__ = "leave_balances"
    __table_args__ = (
        UniqueConstraint("user_id", "leave_type", "year"),
        one_of("leave_type", "annual", "sick", "casual"),
        CheckConstraint("used_days >= 0 AND used_days <= total_days", name="days"),
    )

    user_id: Mapped[uuid.UUID] = user_fk()
    leave_type: Mapped[str]
    year: Mapped[int]
    total_days: Mapped[int]
    used_days: Mapped[int] = mapped_column(default=0)


class LeaveRequest(Changing, Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key"),
        one_of("leave_type", "annual", "sick", "casual"),
        one_of("status", "pending", "approved", "rejected", "cancelled"),
        CheckConstraint("end_date >= start_date AND days > 0", name="dates"),
    )

    user_id: Mapped[uuid.UUID] = user_fk()
    leave_type: Mapped[str]
    start_date: Mapped[date]
    end_date: Mapped[date]
    days: Mapped[int]
    reason: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]
    idempotency_key: Mapped[str]


class Ticket(Changing, Base):
    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key"),
        one_of("priority", "low", "medium", "high"),
        one_of("status", "open", "in_progress", "resolved", "closed"),
    )

    user_id: Mapped[uuid.UUID] = user_fk()
    title: Mapped[str]
    description: Mapped[str]
    priority: Mapped[str] = mapped_column(default="medium")
    status: Mapped[str] = mapped_column(default="open")
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    idempotency_key: Mapped[str]


class TicketEvent(Row, Base):
    """A comment, resolution note or change on a ticket. Rows are only ever added."""

    __tablename__ = "ticket_events"
    __table_args__ = (
        UniqueConstraint("actor_id", "idempotency_key"),
        one_of("kind", "comment", "resolution", "status", "priority", "assignee"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tickets.id"), index=True)
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str]
    body: Mapped[str]
    idempotency_key: Mapped[str | None]


class Announcement(Row, Base):
    __tablename__ = "announcements"
    __table_args__ = (UniqueConstraint("author_id", "idempotency_key"),)

    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str]
    body: Mapped[str]
    idempotency_key: Mapped[str]


class AccessRequest(Changing, Base):
    __tablename__ = "access_requests"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key"),
        one_of("status", "pending_manager", "pending_it", "fulfilled", "rejected"),
    )

    user_id: Mapped[uuid.UUID] = user_fk()
    resource: Mapped[str]
    justification: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending_manager")
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    fulfilled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    idempotency_key: Mapped[str]


class Conversation(Changing, Base):
    __tablename__ = "conversations"

    user_id: Mapped[uuid.UUID] = user_fk()
    title: Mapped[str]


class ConversationMessage(Row, Base):
    """A persisted, user-owned transcript entry for the assistant workspace."""

    __tablename__ = "conversation_messages"
    __table_args__ = (one_of("role", "user", "assistant"),)

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
    )
    role: Mapped[str]
    content: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[dict | None]


class PendingAction(Changing, Base):
    __tablename__ = "pending_actions"
    __table_args__ = (one_of("status", "pending", "executed", "cancelled", "expired"),)

    user_id: Mapped[uuid.UUID] = user_fk()
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id"),
        index=True,
    )
    action: Mapped[str]
    params: Mapped[dict]
    params_hash: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending")
    expires_at: Mapped[datetime]


class AuditLog(Row, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        one_of("outcome", "success", "denied", "failure"),
        Index("ix_audit_logs_created_at", "created_at"),
    )

    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"),
        index=True,
    )
    action: Mapped[str]
    target_type: Mapped[str]
    target_id: Mapped[str | None]
    outcome: Mapped[str]
    details: Mapped[dict | None]
    request_id: Mapped[str | None]


class Document(Changing, Base):
    __tablename__ = "documents"
    __table_args__ = (one_of("visibility", "general", "hr", "it"),)

    title: Mapped[str]
    source_path: Mapped[str] = mapped_column(unique=True)
    department: Mapped[str]
    visibility: Mapped[str]
    version: Mapped[int] = mapped_column(default=1)
    is_current: Mapped[bool] = mapped_column(default=True)
    content_hash: Mapped[str]


class DocumentChunk(Row, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "position"),
        Index(
            "ix_document_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        index=True,
    )
    position: Mapped[int]
    content: Mapped[str]
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
