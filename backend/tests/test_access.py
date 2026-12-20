from datetime import date

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db.models import LeaveRequest, User
from app.adapters.db.scoping import visible_user_filter
from app.api.access import Access, require_permission
from app.core.errors import install_error_handlers
from app.domain.permissions import Scope
from tests.test_auth import auth

guarded = FastAPI()
install_error_handlers(guarded)


@guarded.get("/audit")
def audit(access: Access = Depends(require_permission("audit:read"))) -> dict[str, str]:  # noqa: B008
    return {"scope": access.scope.name}


@pytest.mark.usefixtures("seeded")
def test_guarded_route_allows_only_permitted_roles(client: TestClient) -> None:
    route = TestClient(guarded)

    assert route.get("/audit").status_code == 401
    forbidden = route.get("/audit", headers=auth(client, "neha@nexora.example"))
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden"
    allowed = route.get("/audit", headers=auth(client, "meera@nexora.example"))
    assert allowed.status_code == 200
    assert allowed.json() == {"scope": "ALL"}


@pytest.mark.usefixtures("seeded")
def test_permissions_endpoint_reflects_roles(client: TestClient) -> None:
    def permissions(email: str) -> dict[str, str]:
        response = client.get("/api/v1/me/permissions", headers=auth(client, email))
        return response.json()["permissions"]

    assert permissions("neha@nexora.example")["leave:read"] == "own"
    assert permissions("vikram@nexora.example")["leave:read"] == "team"
    assert permissions("priya@nexora.example")["hr_doc:read"] == "all"
    assert "audit:read" not in permissions("priya@nexora.example")
    assert permissions("meera@nexora.example")["audit:read"] == "all"


@pytest.mark.usefixtures("seeded")
def test_visible_user_filter_limits_rows(session: Session) -> None:
    users = {u.email.split("@")[0]: u for u in session.scalars(select(User))}
    for name, user in users.items():
        session.add(
            LeaveRequest(
                user_id=user.id,
                leave_type="annual",
                start_date=date(2027, 1, 4),
                end_date=date(2027, 1, 5),
                days=2,
                idempotency_key=f"key-{name}",
            )
        )
    session.commit()

    def visible(actor: str, scope: Scope) -> set[str]:
        rows = session.scalars(
            select(LeaveRequest.idempotency_key).where(
                visible_user_filter(users[actor].id, scope, LeaveRequest.user_id)
            )
        )
        return {key.removeprefix("key-") for key in rows}

    assert visible("neha", Scope.OWN) == {"neha"}
    assert visible("vikram", Scope.TEAM) == {"vikram", "neha", "arjun"}
    assert len(visible("priya", Scope.ALL)) == 7
