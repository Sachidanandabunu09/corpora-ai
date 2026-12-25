from alembic import context
from sqlalchemy import create_engine

from app.adapters.db.models import Base
from app.core.config import settings

LANGGRAPH_CHECKPOINT_TABLES = {
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
}


def include_name(name, type_, parent_names):
    return not (type_ == "table" and name in LANGGRAPH_CHECKPOINT_TABLES)


with create_engine(settings.sqlalchemy_url).connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_name=include_name,
    )

    with context.begin_transaction():
        context.run_migrations()
