from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends

from app.adapters.db import audit
from app.api.deps import CurrentUser, CurrentUserDep, get_current_user
from app.core.config import settings
from app.core.errors import ApiError
from app.core.rate_limit import ai_limiter
from app.domain.permissions import Scope, can_act_on, scope_for


@dataclass(frozen=True)
class Access:
    current: CurrentUser
    permission: str
    scope: Scope

    def allows(self, target_user_id: UUID, target_manager_id: UUID | None = None) -> bool:
        return can_act_on(
            self.permission,
            self.scope,
            actor_id=self.current.user.id,
            target_user_id=target_user_id,
            target_manager_id=target_manager_id,
        )


def require_permission(permission: str) -> Callable[..., Access]:
    """Use as `access: Access = Depends(require_permission("leave:read"))` in a route."""

    def dependency(current: CurrentUser = Depends(get_current_user)) -> Access:  # noqa: B008
        scope = scope_for(current.roles, permission)
        if scope is None:
            audit.record(
                action=permission,
                outcome=audit.DENIED,
                target_type="permission",
                actor_id=current.user.id,
                details={"roles": sorted(current.roles)},
            )
            raise ApiError(403, "forbidden", "You do not have permission to do this.")
        return Access(current=current, permission=permission, scope=scope)

    return dependency


def ai_rate_limit(current: CurrentUserDep) -> None:
    retry_after = ai_limiter.hit(
        f"ai:{current.user.id}", settings.ai_request_limit, settings.ai_window_seconds
    )
    if retry_after is not None:
        raise ApiError(
            429,
            "rate_limited",
            "Too many AI requests. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )
