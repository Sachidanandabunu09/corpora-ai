"""Regression tests for V1 administration, directory, ticket and document fixes."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.adapters.db.models import Department, Document, User, UserRole
from app.api.providers import get_embedder
from app.main import app
from app.services import users as user_service
from app.services.ingestion import ingest_directory, ingest_document
from tests.fakes import FakeEmbedder
from tests.test_auth import auth

MEERA = "meera@nexora.example"
PRIYA = "priya@nexora.example"
ASHA = "asha@nexora.example"
VIKRAM = "vikram@nexora.example"
NEHA = "neha@nexora.example"
RAHUL = "rahul@nexora.example"
PASSWORD = "another-long-password"


def person(session: Session, email: str) -> User:
    session.expire_all()
    return session.scalar(select(User).where(User.email == email))


def token_for(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_account(
    client: TestClient,
    session: Session,
    email: str,
    *,
    department: str = "engineering",
    roles: list[str] | None = None,
    manager: str | None = VIKRAM,
    actor: str = MEERA,
):
    body = {
        "email": email,
        "full_name": "Test Account",
        "department": department,
        "password": PASSWORD,
        "roles": roles or [],
        "manager_id": str(person(session, manager).id) if manager else None,
    }
    return client.post("/api/v1/users", json=body, headers=auth(client, actor))


def document(title: str, department: str = "it", body: str = "Restart the router.") -> str:
    return f"---\ntitle: {title}\ndepartment: {department}\nvisibility: general\n---\n\n{body}"


@pytest.mark.usefixtures("seeded")
def test_departments_can_be_managed_and_users_need_an_existing_department(
    client: TestClient, session: Session
) -> None:
    admin = auth(client, MEERA)
    departments = client.get("/api/v1/admin/departments", headers=admin)
    assert departments.status_code == 200
    assert {row["name"] for row in departments.json()} >= {
        "management",
        "engineering",
        "hr",
        "it",
        "administration",
    }
    assert client.get("/api/v1/admin/departments", headers=auth(client, PRIYA)).status_code == 403

    assert (
        client.post("/api/v1/admin/departments", json={"name": "Bad!"}, headers=admin).status_code
        == 422
    )
    created = client.post("/api/v1/admin/departments", json={"name": "finance"}, headers=admin)
    assert created.status_code == 201 and created.json()["name"] == "finance"
    department_id = created.json()["id"]
    assert (
        client.post(
            "/api/v1/admin/departments", json={"name": "finance"}, headers=admin
        ).status_code
        == 409
    )

    account = create_account(client, session, "finance@nexora.example", department="finance")
    assert account.status_code == 201 and account.json()["department"] == "finance"
    unknown = create_account(client, session, "unknown@nexora.example", department="nowhere")
    assert unknown.status_code == 422 and unknown.json()["error"]["code"] == "invalid_department"
    user_id = account.json()["id"]
    assert (
        client.patch(
            f"/api/v1/users/{user_id}", json={"department": "nowhere"}, headers=admin
        ).status_code
        == 422
    )

    renamed = client.patch(
        f"/api/v1/admin/departments/{department_id}", json={"name": "finance ops"}, headers=admin
    )
    assert renamed.status_code == 200 and renamed.json()["name"] == "finance ops"
    session.expire_all()
    assert session.get(User, uuid.UUID(user_id)).department == "finance ops"
    assert (
        client.delete(f"/api/v1/admin/departments/{department_id}", headers=admin).status_code
        == 409
    )

    moved = client.patch(
        f"/api/v1/users/{user_id}", json={"department": "engineering"}, headers=admin
    )
    assert moved.status_code == 200 and moved.json()["department"] == "engineering"
    deleted = client.delete(f"/api/v1/admin/departments/{department_id}", headers=admin)
    assert deleted.status_code == 204
    assert session.get(Department, uuid.UUID(department_id)) is None


@pytest.mark.usefixtures("seeded")
def test_manager_and_last_admin_integrity_guards(client: TestClient, session: Session) -> None:
    admin = auth(client, MEERA)
    asha = person(session, ASHA)
    assert asha.manager_id is None and session.scalar(
        select(func.count()).select_from(User).where(User.manager_id == asha.id)
    )
    blocked_roles = client.patch(
        f"/api/v1/users/{asha.id}", json={"roles": ["employee"]}, headers=admin
    )
    assert blocked_roles.status_code == 409
    assert blocked_roles.json()["error"]["code"] == "manager_has_reports"
    blocked_active = client.patch(
        f"/api/v1/users/{asha.id}", json={"is_active": False}, headers=admin
    )
    assert blocked_active.status_code == 409
    assert blocked_active.json()["error"]["code"] == "manager_has_reports"

    lead = create_account(client, session, "lead@nexora.example", roles=["manager"])
    assert lead.status_code == 201
    lead_id = lead.json()["id"]
    member = create_account(client, session, "member@nexora.example", manager="lead@nexora.example")
    assert member.status_code == 201
    blocked_lead = client.patch(
        f"/api/v1/users/{lead_id}", json={"is_active": False}, headers=admin
    )
    assert (
        blocked_lead.status_code == 409
        and blocked_lead.json()["error"]["code"] == "manager_has_reports"
    )
    reassigned = client.patch(
        f"/api/v1/users/{member.json()['id']}", json={"manager_id": str(asha.id)}, headers=admin
    )
    assert reassigned.status_code == 200
    assert (
        client.patch(
            f"/api/v1/users/{lead_id}", json={"is_active": False}, headers=admin
        ).status_code
        == 200
    )

    second = create_account(
        client,
        session,
        "second-admin@nexora.example",
        department="administration",
        roles=["system_admin"],
        manager=None,
    )
    assert second.status_code == 201
    second_id = second.json()["id"]
    second_headers = token_for(client, "second-admin@nexora.example")
    assert (
        client.patch(
            f"/api/v1/users/{person(session, MEERA).id}",
            json={"is_active": False},
            headers=second_headers,
        ).status_code
        == 200
    )
    meera_id = person(session, MEERA).id
    session.expire_all()
    second_user = person(session, "second-admin@nexora.example")
    with pytest.raises(user_service.UserRuleError) as error:
        user_service.update_user(session, second_user, {"roles": ["employee"]}, actor_id=meera_id)
    assert error.value.code == "last_admin"

    assert (
        client.patch(
            f"/api/v1/users/{meera_id}", json={"is_active": True}, headers=second_headers
        ).status_code
        == 200
    )
    removed = client.patch(
        f"/api/v1/users/{second_id}", json={"roles": ["employee"]}, headers=admin
    )
    assert removed.status_code == 200 and "system_admin" not in removed.json()["roles"]


@pytest.mark.usefixtures("seeded")
def test_upload_keeps_bundled_documents_and_validates_embedding_dimensions(
    client: TestClient, session: Session
) -> None:
    ingest_directory(session, FakeEmbedder())
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    bundled = session.scalar(
        select(Document).where(Document.source_path == "data/policies/vpn-guide.md")
    )
    assert bundled is not None
    before = session.scalar(select(func.count()).select_from(Document))
    try:
        upload = client.post(
            "/api/v1/documents",
            json={"filename": "vpn-guide.md", "content": document("VPN upload", body="Step one.")},
            headers=auth(client, RAHUL),
        )
        assert upload.status_code == 201 and upload.json()["result"] == "added"
        upload_id = upload.json()["id"]
        assert upload_id != str(bundled.id)
        session.expire_all()
        bundled = session.scalar(
            select(Document).where(Document.source_path == "data/policies/vpn-guide.md")
        )
        added = session.scalar(
            select(Document).where(Document.source_path == "uploads/vpn-guide.md")
        )
        assert bundled is not None and added is not None and bundled.id != added.id
        assert session.scalar(select(func.count()).select_from(Document)) == before + 1
        updated = client.post(
            "/api/v1/documents",
            json={"filename": "vpn-guide.md", "content": document("VPN upload", body="Step two.")},
            headers=auth(client, RAHUL),
        )
        assert updated.status_code == 200 and updated.json()["result"] == "updated"
        assert updated.json()["id"] == upload_id
    finally:
        app.dependency_overrides.clear()

    class SmallEmbedder(FakeEmbedder):
        dimensions = 3

    app.dependency_overrides[get_embedder] = lambda: SmallEmbedder()
    try:
        mismatch = client.post(
            "/api/v1/documents",
            json={"filename": "small.md", "content": document("Small")},
            headers=auth(client, RAHUL),
        )
        assert mismatch.status_code == 503
        assert mismatch.json()["error"]["code"] == "embedding_configuration"
    finally:
        app.dependency_overrides.clear()
    with pytest.raises(ValueError, match="1536"):
        ingest_document(session, SmallEmbedder(), "uploads/direct.md", document("Direct"))


@pytest.mark.usefixtures("seeded")
def test_closed_ticket_cannot_change_priority_or_assignee_and_agents_are_active(
    client: TestClient, session: Session
) -> None:
    neha_headers = auth(client, NEHA)
    rahul_headers = auth(client, RAHUL)
    ticket = client.post(
        "/api/v1/tickets",
        json={"title": "VPN issue", "description": "Drops every hour", "priority": "medium"},
        headers=neha_headers | {"Idempotency-Key": "closed-ticket-guard"},
    ).json()
    closed = client.patch(
        f"/api/v1/tickets/{ticket['id']}", json={"status": "closed"}, headers=rahul_headers
    )
    assert closed.status_code == 200
    assert (
        client.patch(
            f"/api/v1/tickets/{ticket['id']}", json={"priority": "high"}, headers=rahul_headers
        ).json()["error"]["code"]
        == "ticket_closed"
    )
    assert (
        client.patch(
            f"/api/v1/tickets/{ticket['id']}",
            json={"assignee_id": str(person(session, RAHUL).id)},
            headers=rahul_headers,
        ).json()["error"]["code"]
        == "ticket_closed"
    )

    second = create_account(
        client, session, "it2@nexora.example", department="it", roles=["it_support"]
    )
    assert second.status_code == 201
    second_id = second.json()["id"]
    agents = client.get("/api/v1/tickets/agents", headers=rahul_headers)
    assert agents.status_code == 200
    assert {row["full_name"] for row in agents.json()} >= {"Test Account"}
    assert any(row["id"] == second_id for row in agents.json())
    assert (
        client.patch(
            f"/api/v1/users/{second_id}", json={"is_active": False}, headers=auth(client, MEERA)
        ).status_code
        == 200
    )
    active_agents = client.get("/api/v1/tickets/agents", headers=rahul_headers).json()
    assert all(row["id"] != second_id for row in active_agents)

    fresh = client.post(
        "/api/v1/tickets",
        json={"title": "Second issue", "description": "Cannot sign in", "priority": "low"},
        headers=neha_headers | {"Idempotency-Key": "inactive-assignee-guard"},
    ).json()
    invalid = client.patch(
        f"/api/v1/tickets/{fresh['id']}", json={"assignee_id": second_id}, headers=rahul_headers
    )
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid_assignee"
    assigned = client.patch(
        f"/api/v1/tickets/{fresh['id']}",
        json={"assignee_id": str(person(session, RAHUL).id)},
        headers=rahul_headers,
    )
    assert assigned.status_code == 200 and assigned.json()["assignee_id"] == str(
        person(session, RAHUL).id
    )


@pytest.mark.usefixtures("seeded")
def test_leave_and_access_requests_require_an_active_manager_role(
    client: TestClient, session: Session
) -> None:
    headers = auth(client, NEHA)
    manager = person(session, VIKRAM)
    session.execute(
        delete(UserRole).where(UserRole.user_id == manager.id, UserRole.role == "manager")
    )
    session.commit()
    leave = client.post(
        "/api/v1/leave/requests",
        json={
            "leave_type": "annual",
            "start_date": "2027-01-11",
            "end_date": "2027-01-11",
            "reason": "Appointment",
        },
        headers=headers | {"Idempotency-Key": "manager-role-removed-leave"},
    )
    assert leave.status_code == 422 and leave.json()["error"]["code"] == "no_approver"
    access = client.post(
        "/api/v1/access-requests",
        json={"resource": "Analytics", "justification": "Need reporting access"},
        headers=headers | {"Idempotency-Key": "manager-role-removed-access"},
    )
    assert access.status_code == 422 and access.json()["error"]["code"] == "no_approver"
