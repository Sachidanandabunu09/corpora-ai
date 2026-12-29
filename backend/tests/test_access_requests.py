"""Access requests, the approval inbox and the chat workflow (journey 5)."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.adapters.db.models import AccessRequest, AuditLog, PendingAction, User, UserRole
from app.api.providers import get_chat_model, get_checkpointer, get_embedder
from app.main import app
from tests.fakes import FakeEmbedder
from tests.test_answering import StubChat
from tests.test_auth import auth

NEHA, ARJUN = "neha@nexora.example", "arjun@nexora.example"
VIKRAM, ASHA = "vikram@nexora.example", "asha@nexora.example"
RAHUL, MEERA = "rahul@nexora.example", "meera@nexora.example"
BODY = {"resource": "Finance folder", "justification": "Quarterly audit work"}


def submit(client, email=NEHA, key="key-00000001", **changes):
    headers = {**auth(client, email), "Idempotency-Key": key}
    return client.post("/api/v1/access-requests", json={**BODY, **changes}, headers=headers)


def act(client, email, request_id, step, decision):
    return client.post(
        f"/api/v1/access-requests/{request_id}/{step}",
        json={"decision": decision},
        headers=auth(client, email),
    )


def listed(client, email):
    return client.get("/api/v1/access-requests", headers=auth(client, email)).json()


def inbox(client, email):
    return client.get("/api/v1/approvals", headers=auth(client, email))


@pytest.mark.usefixtures("seeded")
def test_manager_approves_then_it_fulfils(client: TestClient, session: Session) -> None:
    created = submit(client)
    request_id = created.json()["id"]
    assert (created.status_code, created.json()["status"]) == (201, "pending_manager")
    assert [r["id"] for r in inbox(client, VIKRAM).json()["access_to_approve"]] == [request_id]
    assert inbox(client, RAHUL).json()["access_to_fulfil"] == []
    assert listed(client, RAHUL) == []

    assert act(client, VIKRAM, request_id, "decision", "approve").json()["status"] == "pending_it"
    assert [r["id"] for r in inbox(client, RAHUL).json()["access_to_fulfil"]] == [request_id]
    assert act(client, RAHUL, request_id, "fulfil", "fulfil").json()["status"] == "fulfilled"
    assert act(client, RAHUL, request_id, "fulfil", "fulfil").status_code == 409
    assert listed(client, ARJUN) == []
    events = session.scalars(
        select(AuditLog).where(
            AuditLog.action.in_(("access.request", "access.approve", "access.fulfil"))
        )
    ).all()
    assert {event.action for event in events} == {
        "access.request",
        "access.approve",
        "access.fulfil",
    }
    assert all(event.outcome == "success" and event.target_id == request_id for event in events)


@pytest.mark.usefixtures("seeded")
def test_only_the_direct_manager_decides_and_it_cannot_skip_the_step(client) -> None:
    request_id = submit(client).json()["id"]

    assert act(client, ASHA, request_id, "decision", "approve").status_code == 404
    assert act(client, ARJUN, request_id, "decision", "approve").status_code == 403
    assert act(client, RAHUL, request_id, "fulfil", "fulfil").status_code == 409
    assert act(client, VIKRAM, request_id, "decision", "reject").json()["status"] == "rejected"
    assert act(client, VIKRAM, request_id, "decision", "approve").status_code == 409


@pytest.mark.usefixtures("seeded")
def test_nobody_decides_or_fulfils_their_own_request(client: TestClient) -> None:
    mine = submit(client, VIKRAM, "key-vikram01").json()["id"]
    assert act(client, VIKRAM, mine, "decision", "approve").status_code == 403

    its = submit(client, RAHUL, "key-rahul001")
    assert its.status_code == 201, its.text
    manager = VIKRAM
    if not inbox(client, manager).json()["access_to_approve"]:
        manager = ASHA
    act(client, manager, its.json()["id"], "decision", "approve")
    assert act(client, RAHUL, its.json()["id"], "fulfil", "fulfil").status_code == 403
    assert inbox(client, RAHUL).json()["access_to_fulfil"] == []


@pytest.mark.usefixtures("seeded")
def test_repeats_duplicates_and_missing_manager(client: TestClient) -> None:
    first = submit(client)
    repeat = submit(client)
    assert repeat.status_code == 200 and repeat.json()["id"] == first.json()["id"]
    assert submit(client, resource="Other").json()["error"]["code"] == "idempotency_key_reused"
    again = submit(client, key="key-00000002", resource="  finance   FOLDER ")
    assert again.json()["error"]["code"] == "duplicate_request"
    assert submit(client, ASHA).json()["error"]["code"] == "no_approver"
    assert inbox(client, NEHA).status_code == 403


@pytest.mark.usefixtures("seeded")
def test_chat_request_waits_for_an_exact_yes(client: TestClient, session: Session) -> None:
    saver = InMemorySaver()
    model = StubChat(
        json.dumps({"route": "access_request"}),
        json.dumps({"resource": "Finance folder", "justification": None}),
        json.dumps({"route": "access_request"}),
        json.dumps({"resource": None, "justification": "Quarterly audit work"}),
    )
    app.dependency_overrides[get_chat_model] = lambda: model
    app.dependency_overrides[get_checkpointer] = lambda: saver
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    headers = auth(client, NEHA)

    def say(message, previous=None):
        body = {"message": message}
        if previous:
            body |= {"context": previous["context"], "conversation_id": previous["conversation_id"]}
        return client.post("/api/v1/chat", json=body, headers=headers).json()

    def count() -> int:
        session.expire_all()
        return session.scalar(select(func.count()).select_from(AccessRequest))

    try:
        first = say("I need the finance folder")
        second = say("for the quarterly audit work", first)
        assert first["status"] == "needs_input" and second["status"] == "needs_confirmation"
        assert "Vikram" in second["summary"] and count() == 0

        done = say("yes", second)
        assert done["status"] == "done" and count() == 1
        owner = session.get(AccessRequest, uuid.UUID(done["result_id"])).user_id
        assert session.get(User, owner).email == NEHA
    finally:
        app.dependency_overrides.clear()


@pytest.mark.usefixtures("seeded")
def test_chat_rejection_does_not_create_an_access_request(
    client: TestClient, session: Session
) -> None:
    model = StubChat(
        json.dumps({"route": "access_request"}),
        json.dumps({"resource": "Finance folder", "justification": "Quarterly audit work"}),
    )
    saver = InMemorySaver()
    app.dependency_overrides[get_chat_model] = lambda: model
    app.dependency_overrides[get_checkpointer] = lambda: saver
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    headers = auth(client, NEHA)

    try:
        proposal = client.post(
            "/api/v1/chat",
            json={"message": "I need the finance folder for quarterly audit work"},
            headers=headers,
        ).json()
        assert proposal["status"] == "needs_confirmation"
        assert session.scalar(select(func.count()).select_from(AccessRequest)) == 0

        declined = client.post(
            "/api/v1/chat",
            json={
                "message": "no",
                "context": proposal["context"],
                "conversation_id": proposal["conversation_id"],
            },
            headers=headers,
        ).json()

        session.expire_all()
        action = session.scalar(select(PendingAction))
        assert declined["status"] == "cancelled"
        assert session.scalar(select(func.count()).select_from(AccessRequest)) == 0
        assert action.action == "access.request" and action.status == "cancelled"
        assert {"assistant.access.proposed", "assistant.access.cancelled"} <= set(
            session.scalars(select(AuditLog.action))
        )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.usefixtures("seeded")
def test_access_confirmation_rechecks_request_permission(
    client: TestClient, session: Session
) -> None:
    model = StubChat(
        json.dumps({"route": "access_request"}),
        json.dumps({"resource": "Finance folder", "justification": "Quarterly audit work"}),
    )
    app.dependency_overrides[get_chat_model] = lambda: model
    app.dependency_overrides[get_checkpointer] = lambda: InMemorySaver()
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    headers = auth(client, NEHA)

    try:
        proposal = client.post(
            "/api/v1/chat",
            json={"message": "I need the finance folder for quarterly audit work"},
            headers=headers,
        ).json()
        assert proposal["status"] == "needs_confirmation"
        session.execute(
            delete(UserRole).where(
                UserRole.user_id == session.scalar(select(User.id).where(User.email == NEHA)),
                UserRole.role == "employee",
            )
        )
        session.commit()

        denied = client.post(
            f"/api/v1/actions/{proposal['context']['action_id']}/confirm", headers=headers
        )

        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "forbidden"
        assert session.scalar(select(func.count()).select_from(AccessRequest)) == 0
        action = session.scalar(
            select(PendingAction).where(PendingAction.id == proposal["context"]["action_id"])
        )
        assert action.action == "access.request" and action.status == "pending"
        denied_action = session.scalar(select(AuditLog.action).where(AuditLog.outcome == "denied"))
        assert denied_action == "access:request"
    finally:
        app.dependency_overrides.clear()
