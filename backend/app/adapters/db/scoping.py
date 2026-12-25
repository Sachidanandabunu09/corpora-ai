from uuid import UUID

from sqlalchemy import ColumnElement, or_, select, true
from sqlalchemy.orm import InstrumentedAttribute

from app.adapters.db.models import User
from app.domain.permissions import Scope


def visible_user_filter(
    actor_id: UUID, scope: Scope, user_id_column: InstrumentedAttribute[UUID]
) -> ColumnElement[bool]:
    """A WHERE condition keeping only rows whose owner the actor may see."""
    if scope is Scope.ALL:
        return true()
    if scope is Scope.TEAM:
        reports = select(User.id).where(User.manager_id == actor_id)
        return or_(user_id_column == actor_id, user_id_column.in_(reports))
    return user_id_column == actor_id
