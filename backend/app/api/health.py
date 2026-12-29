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

router = APIRouter()
ALEMBIC_CONFIG = Path(__file__).resolve().parents[2] / "alembic.ini"


@lru_cache(maxsize=1)
def _migration_head() -> str | None:
    return ScriptDirectory.from_config(Config(str(ALEMBIC_CONFIG))).get_current_head()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "environment": settings.environment}


@router.get("/ready")
def readiness(response: Response) -> dict[str, str]:
    """Check database schema and model configuration without making paid API calls."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            revisions = (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
            )
        if revisions != [_migration_head()]:
            response.status_code = 503
            return {"status": "not_ready"}
        build_chat_model()
        build_embedder()
    except (CommandError, SQLAlchemyError, ConfigError):
        response.status_code = 503
        return {"status": "not_ready"}
    return {"status": "ready"}
