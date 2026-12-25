import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db.models import User, UserRole
from app.adapters.db.session import get_session
from app.core.errors import ApiError
from app.core.security import decode_access_token

SessionDep = Annotated[Session, Depends(get_session)]
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    user: User
    roles: frozenset[str]


def get_current_user(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CurrentUser:
    unauthorized = ApiError(401, "unauthorized", "Sign in to continue.")
    if credentials is None:
        raise unauthorized
    subject = decode_access_token(credentials.credentials)
    if subject is None:
        raise unauthorized
    try:
        user = session.get(User, uuid.UUID(subject))
    except ValueError:
        raise unauthorized from None
    if user is None or not user.is_active:
        raise unauthorized
    roles = session.scalars(select(UserRole.role).where(UserRole.user_id == user.id))
    return CurrentUser(user=user, roles=frozenset(roles))


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
