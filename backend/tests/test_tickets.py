import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db.models import AuditLog, Ticket, User
from app.domain.tickets import TicketRuleError, check_transition
from tests.test_auth import auth

NEHA, ARJUN, RAHUL, PRIYA, MEERA = (
    f"{n}@nexora.example" for n in ("neha", "arjun", "rahul", "priya", "meera")
)


def create(client, email=NEHA, title="VPN will not connect", key=None, **fields):
    body = {"title": title, "description": "It times out after I sign in.", **fields}
    headers = {**auth(client, email), "Idempotency-Key": key or uuid.uuid4().hex}
    return client.post("/api/v1/tickets", json=body, headers=headers)


def patch(client, ticket_id, email=RAHUL, **changes):
    return client.patch(f"/api/v1/tickets/{ticket_id}", json=changes, headers=auth(client, email))


def user_id(session: Session, email: str) -> str:
    return str(session.scalar(select(User.id).where(User.email == email)))


def test_transitions() -> None:
    check_transition("open", "in_progress")
    check_transition("resolved", "open")
    check_transition("closed", "closed")
    for current, new in [("closed", "open"), ("resolved", "in_progress")]:
        with pytest.raises(TicketRuleError):
            check_transition(current, new)


@pytest.mark.usefixtures("seeded")
def test_create_ticket(client: TestClient) -> None:
    response = create(client)

    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["priority"], body["duplicate"]) == ("open", "medium", False)
    assert body["assignee_id"] is None


@pytest.mark.usefixtures("seeded")
def test_input_rules(client: TestClient) -> None:
    assert create(client, title="x").status_code == 422
    assert create(client, description="no").status_code == 422
    assert create(client, priority="urgent").status_code == 422
    no_key = client.post(
        "/api/v1/tickets",
        json={"title": "Printer jam", "description": "Paper is stuck."},
        headers=auth(client),
    )
    assert no_key.status_code == 422 and no_key.json()["error"]["code"] == "invalid_input"
    assert client.post("/api/v1/tickets", json={}).status_code == 401


@pytest.mark.usefixtures("seeded")
def test_same_key_is_not_duplicated_and_different_content_is_refused(
    client: TestClient, session: Session
) -> None:
    first = create(client, key="repeat-key-1")
    second = create(client, key="repeat-key-1")

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json()["id"] == first.json()["id"] and second.json()["duplicate"] is True
    assert len(session.scalars(select(Ticket)).all()) == 1
    different = create(client, key="repeat-key-1", priority="high")
    assert (
        different.status_code == 409
        and different.json()["error"]["code"] == "idempotency_key_reused"
    )


@pytest.mark.usefixtures("seeded")
def test_an_open_ticket_with_the_same_title_is_a_duplicate_until_it_is_closed(
    client: TestClient,
) -> None:
    first = create(client).json()["id"]

    again = create(client, title="  vpn WILL not connect ")
    assert again.status_code == 409 and again.json()["error"]["code"] == "duplicate_ticket"
    assert (
        create(client, email=ARJUN).status_code == 201
    )  # someone else may report the same problem
    assert patch(client, first, status="closed").status_code == 200
    assert create(client).status_code == 201


@pytest.mark.usefixtures("seeded")
def test_lists_follow_the_scope_of_each_role(client: TestClient) -> None:
    create(client, email=NEHA)
    create(client, email=ARJUN)

    def visible(email: str) -> int:
        return len(client.get("/api/v1/tickets", headers=auth(client, email)).json())

    assert visible(NEHA) == 1
    assert visible(ARJUN) == 1
    assert visible(RAHUL) == 2  # IT support sees every ticket
    assert (
        visible(PRIYA) == 1 - 1
    )  # HR has no ticket permission beyond the employee role: own tickets only
    assert visible(MEERA) == 0
    only_open = client.get("/api/v1/tickets?status=resolved", headers=auth(client, RAHUL)).json()
    assert only_open == []


@pytest.mark.usefixtures("seeded")
def test_reading_a_ticket_respects_scope_and_logs_denials(
    client: TestClient, session: Session
) -> None:
    ticket_id = create(client, email=NEHA).json()["id"]
    url = f"/api/v1/tickets/{ticket_id}"

    assert client.get(url, headers=auth(client, NEHA)).status_code == 200
    assert client.get(url, headers=auth(client, RAHUL)).status_code == 200
    assert client.get(url, headers=auth(client, ARJUN)).status_code == 404
    assert (
        client.get(f"/api/v1/tickets/{uuid.uuid4()}", headers=auth(client, ARJUN)).status_code
        == 404
    )
    denied = session.scalars(select(AuditLog).where(AuditLog.outcome == "denied")).all()
    assert len(denied) == 1 and denied[0].action == "ticket:read"


@pytest.mark.usefixtures("seeded")
def test_only_it_support_can_update_tickets(client: TestClient, session: Session) -> None:
    ticket_id = create(client).json()["id"]
    rahul = user_id(session, RAHUL)

    assert patch(client, ticket_id, email=NEHA, status="closed").status_code == 403
    assert patch(client, ticket_id, email=PRIYA, status="closed").status_code == 403
    updated = patch(client, ticket_id, status="in_progress", assignee_id=rahul, priority="high")
    assert updated.status_code == 200
    assert (
        updated.json()["status"],
        updated.json()["assignee_id"],
        updated.json()["priority"],
    ) == (
        "in_progress",
        rahul,
        "high",
    )
    unassigned = patch(client, ticket_id, assignee_id=None)
    assert unassigned.json()["assignee_id"] is None
    assert "ticket.update" in set(session.scalars(select(AuditLog.action)))


@pytest.mark.usefixtures("seeded")
def test_update_rules(client: TestClient, session: Session) -> None:
    ticket_id = create(client).json()["id"]

    not_it = patch(client, ticket_id, assignee_id=user_id(session, ARJUN))
    assert not_it.status_code == 422 and not_it.json()["error"]["code"] == "invalid_assignee"
    assert patch(client, ticket_id).status_code == 422  # nothing to change
    assert patch(client, ticket_id, status="closed").status_code == 200
    reopened = patch(client, ticket_id, status="open")
    assert reopened.status_code == 409 and reopened.json()["error"]["code"] == "invalid_transition"
    assert patch(client, str(uuid.uuid4()), status="closed").status_code == 404
