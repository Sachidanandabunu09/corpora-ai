"""Small structured telemetry events with an explicit safe-field contract."""

import json
import logging
from datetime import UTC, datetime
from typing import Any

_LOGGER = logging.getLogger("corpora.observability")
_LOGGER.setLevel(logging.INFO)
_LOGGER.propagate = False
if not _LOGGER.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _LOGGER.addHandler(_handler)


def emit(event: str, *, level: int = logging.INFO, **fields: Any) -> None:
    """Emit JSON fields only; callers must not pass prompts, user content or credentials."""
    from app.core.request_context import current_request_id

    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        "request_id": current_request_id(),
        **fields,
    }
    _LOGGER.log(level, json.dumps(record, sort_keys=True, separators=(",", ":")))
