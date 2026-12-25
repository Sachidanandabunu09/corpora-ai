from alembic import context
from sqlalchemy import create_engine

from app.adapters.db.models import Base
from app.core.config import settings

with create_engine(settings.sqlalchemy_url).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
