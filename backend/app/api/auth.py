from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.adapters.db import audit
from app.adapters.db.models import User
from app.api.deps import CurrentUserDep, SessionDep
from app.core.errors import ApiError
from app.core.security import DUMMY_HASH, create_access_token, verify_password
from app.domain.permissions import effective_permissions

router = APIRouter()


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MeResponse(BaseModel):
    id: str
    email: str
    full_name: str
    department: str
    roles: list[str]


@router.post("/auth/login")
def login(body: LoginRequest, session: SessionDep) -> TokenResponse:
    user = session.scalar(select(User).where(User.email == body.email.strip().lower()))
    password_ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not user.is_active or not password_ok:
        attempted = body.email.strip().lower()[:254]
        audit.record(
            action="auth.login",
            outcome=audit.FAILURE,
            target_type="user",
            actor_id=user.id if user else None,
            # Only keep text that looks like an email, in case a password was typed there.
            details={"email": attempted} if "@" in attempted else None,
        )
        raise ApiError(401, "invalid_credentials", "Incorrect email or password.")
    audit.record(
        action="auth.login",
        outcome=audit.SUCCESS,
        target_type="user",
        target_id=str(user.id),
        actor_id=user.id,
    )
    token, expires_in = create_access_token(str(user.id))
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me")
def me(current: CurrentUserDep) -> MeResponse:
    user = current.user
    return MeResponse(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        department=user.department,
        roles=sorted(current.roles),
    )


class PermissionsResponse(BaseModel):
    permissions: dict[str, str]


@router.get("/me/permissions")
def my_permissions(current: CurrentUserDep) -> PermissionsResponse:
    granted = effective_permissions(current.roles)
    return PermissionsResponse(
        permissions={name: scope.name.lower() for name, scope in granted.items()}
    )
