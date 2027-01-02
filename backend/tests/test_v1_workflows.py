"""End-to-end regression tests for assistant action and transcript persistence."""

import json
import uuid
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db.models import Conversation, LeaveRequest, PendingAction, User
from app.api.providers import get_chat_model, get_checkpointer, get_embedder
from app.core import clock
from app.main import app
from tests.fakes import FakeEmbedder
from tests.test_answering import StubChat
from tests.test_auth import auth

NEHA = "neha@nexora.example"
TODAY = date(2027, 1, 4)


@pytest.fixture
def ai_deps(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(clock, "today", lambda: TODAY)
    saver = InMemorySaver()

    def install(*replies):
        chat = StubChat(*replies)
        app.dependency_overrides[get_chat_model] = lambda: chat
        app.dependency_overrides[get_checkpointer] = lambda: saver
        app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
        return chat, saver

    yield install
    app.dependency_overrides.clear()


def draft(start="2027-01-11", end="2027-01-13") -> str:
    return json.dumps(
        {"leave_type": "annual", "start_date": start, "end_date": end, "reason": None}
    )


def pending_leave(session: Session, key: str) -> LeaveRequest:
    owner = session.scalar(select(User).where(User.email == NEHA))
    request = LeaveRequest(
        user_id=owner.id,
        leave_type="annual",
        start_date=date(2027, 1, 11),
        end_date=date(2027, 1, 12),
        days=2,
        status="pending",
        idempotency_key=key,
    )
    session.add(request)
    session.commit()
    return request


@pytest.mark.usefixtures("seeded")
def test_explicit_confirm_persists_the_transcript(
    client: TestClient, ai_deps, session: Session
) -> None:
    ai_deps(draft())
    headers = auth(client, NEHA)
    proposal = client.post(
        "/api/v1/leave/assistant",
        json={"message": "Annual leave Monday to Wednesday next week"},
        headers=headers,
    )
    assert proposal.status_code == 200
    body = proposal.json()
    assert body["status"] == "needs_confirmation" and body["action_id"]

    confirmed = client.post(f"/api/v1/actions/{body['action_id']}/confirm", headers=headers)
    assert confirmed.status_code == 200
    done = confirmed.json()
    assert done["status"] == "done" and done["result_id"]

    rows = client.get(
        f"/api/v1/conversations/{body['conversation_id']}/messages", headers=headers
    ).json()
    assert [(row["role"], row["content"]) for row in rows] == [
        ("user", "Confirm"),
        ("assistant", done["reply"]),
    ]
    assert rows[-1]["metadata_json"]["status"] == "done"
    assert rows[-1]["metadata_json"]["result_id"] == done["result_id"]


@pytest.mark.usefixtures("seeded")
def test_explicit_confirm_cancels_pending_leave_and_persists_transcript(
    client: TestClient, ai_deps, session: Session
) -> None:
    ai_deps()
    headers = auth(client, NEHA)
    request = pending_leave(session, "explicit-cancel-confirm")
    proposal = client.post(
        "/api/v1/chat",
        json={"message": "Cancel my pending leave request"},
        headers=headers,
    ).json()
    assert proposal["status"] == "needs_confirmation"
    action_id = proposal["context"]["action_id"]
    confirmed = client.post(f"/api/v1/actions/{action_id}/confirm", headers=headers)
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "done"

    session.expire_all()
    assert session.get(LeaveRequest, request.id).status == "cancelled"
    action = session.get(PendingAction, uuid.UUID(action_id))
    assert action.status == "executed"
    rows = client.get(
        f"/api/v1/conversations/{proposal['conversation_id']}/messages", headers=headers
    ).json()
    assert rows[-2]["content"] == "Confirm" and rows[-1]["content"] == confirmed.json()["reply"]


@pytest.mark.usefixtures("seeded")
def test_explicit_cancel_keeps_pending_leave_and_persists_transcript(
    client: TestClient, ai_deps, session: Session
) -> None:
    ai_deps()
    headers = auth(client, NEHA)
    request = pending_leave(session, "explicit-cancel-dismiss")
    proposal = client.post(
        "/api/v1/chat",
        json={"message": "Cancel my pending leave request"},
        headers=headers,
    ).json()
    action_id = proposal["context"]["action_id"]
    dismissed = client.post(f"/api/v1/actions/{action_id}/cancel", headers=headers)
    assert dismissed.status_code == 200 and dismissed.json()["status"] == "cancelled"

    session.expire_all()
    assert session.get(LeaveRequest, request.id).status == "pending"
    action = session.get(PendingAction, uuid.UUID(action_id))
    assert action.status == "cancelled"
    rows = client.get(
        f"/api/v1/conversations/{proposal['conversation_id']}/messages", headers=headers
    ).json()
    assert rows[-2]["content"] == "Cancel" and rows[-1]["metadata_json"]["status"] == "cancelled"


@pytest.mark.usefixtures("seeded")
def test_chat_shortcut_rejects_an_action_from_another_conversation(
    client: TestClient, ai_deps, session: Session
) -> None:
    ai_deps()
    headers = auth(client, NEHA)
    request = pending_leave(session, "wrong-conversation")
    proposal = client.post(
        "/api/v1/chat",
        json={"message": "Cancel my pending leave request"},
        headers=headers,
    ).json()
    owner = session.scalar(select(User).where(User.email == NEHA))
    other = Conversation(user_id=owner.id, title="Other chat")
    session.add(other)
    session.commit()

    response = client.post(
        "/api/v1/chat",
        json={
            "message": "yes",
            "conversation_id": str(other.id),
            "context": proposal["context"],
        },
        headers=headers,
    )
    assert response.status_code == 404
    session.expire_all()
    assert session.get(LeaveRequest, request.id).status == "pending"
    action = session.get(PendingAction, uuid.UUID(proposal["context"]["action_id"]))
    assert action.status == "pending"


@pytest.mark.usefixtures("seeded")
def test_expired_action_is_marked_expired_and_not_executed(
    client: TestClient, ai_deps, session: Session
) -> None:
    ai_deps()
    headers = auth(client, NEHA)
    request = pending_leave(session, "expired-cancel")
    proposal = client.post(
        "/api/v1/chat",
        json={"message": "Cancel my pending leave request"},
        headers=headers,
    ).json()
    action = session.get(PendingAction, uuid.UUID(proposal["context"]["action_id"]))
    action.expires_at = datetime(2020, 1, 1, tzinfo=UTC)
    session.commit()
    expired = client.post(f"/api/v1/actions/{action.id}/confirm", headers=headers)
    assert expired.status_code == 409 and expired.json()["error"]["code"] == "expired"
    session.expire_all()
    assert session.get(LeaveRequest, request.id).status == "pending"
    assert session.get(PendingAction, action.id).status == "expired"
