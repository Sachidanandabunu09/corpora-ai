import re
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.db.models import AuditLog
from app.adapters.db.session import SessionLocal
from app.core.request_context import current_request_id

SUCCESS, DENIED, FAILURE = "success", "denied", "failure"
_SECRET_KEY = re.compile(r"password|secret|token|authorization|api[_-]?key|cookie", re.IGNORECASE)
_USAGE_COUNT_KEY = re.compile(r"^(input|output)_tokens$", re.IGNORECASE)


def scrub(value: Any) -> Any:
    """Replace the value of any secret-looking key, at any depth."""
    if isinstance(value, dict):
        return {
            key: "[removed]"
            if _SECRET_KEY.search(str(key)) and not _USAGE_COUNT_KEY.match(str(key))
            else scrub(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def record(
    *,
    action: str,
    outcome: str,
    target_type: str,
    target_id: str | None = None,
    actor_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
    session: Session | None = None,
) -> None:
    """Write one audit entry.

    Without a session the entry is saved on its own, so it survives even if the request
    fails afterwards. Pass the request's session to make the entry part of the same
    transaction as the action it describes.
    """
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        outcome=outcome,
        target_type=target_type,
        target_id=target_id,
        details=scrub(details) if details else None,
        request_id=current_request_id(),
    )
    if session is not None:
        session.add(entry)
        return
    with SessionLocal() as own_session:
        own_session.add(entry)
        own_session.commit()
