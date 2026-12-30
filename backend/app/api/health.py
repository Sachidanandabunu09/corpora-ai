
import logging
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from fastapi import APIRouter, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.adapters.db.session import engine
from app.adapters.factory import ConfigError, build_chat_model, build_embedder
from app.core.config import settings
from app.core.telemetry import emit

logger = logging.getLogger(__name__)

router = APIRouter()
ALEMBIC_CONFIG = Path(__file__).resolve().parents[2] / "alembic.ini"


@lru_cache(maxsize=1)
def _migration_head() -> str | None:
    return ScriptDirectory.from_config(
        Config(str(ALEMBIC_CONFIG))
    ).get_current_head()


def _database_failure_fields(error: SQLAlchemyError) -> dict[str, str | None]:
    """Extract only non-sensitive identifiers from a SQLAlchemy error."""
    original = getattr(error, "orig", None)
    sqlstate = None
    for candidate in (original, error):
        if candidate is None:
            continue
        for attribute in ("sqlstate", "pgcode"):
            value = getattr(candidate, attribute, None)
            if isinstance(value, (str, int)) and value:
                sqlstate = str(value)
                break
        if sqlstate is not None:
            break
    return {
        "stage": "database",
        "error_type": type(error).__name__,
        "dbapi_error_type": type(original).__name__ if original is not None else None,
        "sqlstate": sqlstate,
    }


@router.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
    }


@router.get("/ready")
def readiness(response: Response) -> dict[str, str]:
    """Check database schema and model configuration without paid API calls."""

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            revisions = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all()

    except SQLAlchemyError as error:
        emit(
            "readiness.database_failed",
            level=logging.ERROR,
            **_database_failure_fields(error),
        )
        response.status_code = 503
        return {"status": "not_ready"}

    try:
        expected = _migration_head()
    except CommandError:
        logger.error("READINESS_MIGRATION_HEAD_FAILED")
        response.status_code = 503
        return {"status": "not_ready"}

    if revisions != [expected]:
        logger.error(
            "READINESS_MIGRATION_MISMATCH current=%s expected=%s",
            revisions,
            expected,
        )
        response.status_code = 503
        return {"status": "not_ready"}

    try:
        build_chat_model()
        build_embedder()
    except ConfigError:
        logger.error("READINESS_PROVIDER_CONFIG_FAILED")
        response.status_code = 503
        return {"status": "not_ready"}

    return {"status": "ready"}
