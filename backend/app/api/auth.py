from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.adapters.db import audit
from app.adapters.db.models import User
from app.api.deps import CurrentUserDep, SessionDep
from app.core.config import settings
from app.core.errors import ApiError
from app.core.rate_limit import login_account_limiter, login_ip_limiter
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
    designation: str | None
    manager: str | None
    roles: list[str]


def _client_ip(request: Request) -> str:
    if settings.environment == "production":
        forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if forwarded:
            return forwarded[:64]
    return request.client.host if request.client else "unknown"


def _rate_limited(retry_after: int) -> ApiError:
    return ApiError(
        429,
        "rate_limited",
        "Too many attempts. Try again later.",
        headers={"Retry-After": str(retry_after)},
    )


@router.post("/auth/login")
def login(body: LoginRequest, request: Request, session: SessionDep) -> TokenResponse:
    email = body.email.strip().lower()
    ip = _client_ip(request)
    retry_after = login_ip_limiter.hit(
        f"login-ip:{ip}", settings.login_ip_limit, settings.login_window_seconds
    )
    if retry_after is not None:
        raise _rate_limited(retry_after)
    account_key = f"login-account:{ip}:{email}"
    retry_after = login_account_limiter.hit(
        account_key, settings.login_account_limit, settings.login_window_seconds
    )
    if retry_after is not None:
        raise _rate_limited(retry_after)
    user = session.scalar(select(User).where(User.email == email))
    password_ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not user.is_active or not password_ok:
        audit.record(
            action="auth.login",
            outcome=audit.FAILURE,
            target_type="user",
            actor_id=user.id if user else None,
        )
        raise ApiError(401, "invalid_credentials", "Incorrect email or password.")
    login_account_limiter.reset(account_key)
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
def me(current: CurrentUserDep, session: SessionDep) -> MeResponse:
    user = current.user
    manager = session.get(User, user.manager_id) if user.manager_id else None
    return MeResponse(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        department=user.department,
        designation=user.designation,
        manager=manager.full_name if manager else None,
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
