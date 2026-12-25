"""The MCP tools: identity, permissions, audit and the confirmation requirement."""

import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.adapters.db.models import (
    AuditLog,
    Conversation,
    PendingAction,
    Ticket,
    User,
    UserRole,
)
from app.adapters.db.session import SessionLocal
from app.agents.common import fingerprint
from app.core.security import create_access_token
from app.tools.client import ToolClient
from app.tools.server import build_server

TOOLS = {"get_leave_balance", "list_my_leave_requests", "get_ticket_status", "create_ticket"}
PAYLOAD = {"title": "VPN down", "description": "It times out.", "priority": "medium"}


def person(session: Session, name: str) -> User:
    return session.scalar(select(User).where(User.email == f"{name}@nexora.example"))


def tools(session: Session, name: str) -> ToolClient:
    return ToolClient(SessionLocal, person(session, name).id)


def pending(session: Session, name: str, *, confirmed: bool, **changes) -> str:
    user = person(session, name)
    conversation = Conversation(user_id=user.id, title="t")
    session.add(conversation)
    session.flush()
    params = {"thread_id": uuid.uuid4().hex, "payload": PAYLOAD}
    if confirmed:
        params["confirmed_at"] = datetime.now(UTC).isoformat()
    values = {
        "user_id": user.id,
        "conversation_id": conversation.id,
        "action": "ticket.create",
        "params": params,
        "params_hash": fingerprint(str(user.id), "ticket.create", PAYLOAD),
        "status": "pending",
        "expires_at": datetime.now(UTC) + timedelta(minutes=15),
    }
    action = PendingAction(**{**values, **changes})
    session.add(action)
    session.commit()
    return str(action.id)


def ticket_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Ticket))


def test_no_tool_accepts_a_user_id() -> None:
    async def listed():
        async with Client(build_server(SessionLocal, uuid.uuid4())) as client:
            return (await client.list_tools()).tools

    found = asyncio.run(listed())

    assert {t.name for t in found} == TOOLS
    arguments = {name for t in found for name in t.input_schema.get("properties", {})}
    assert arguments == {"year", "action_id"}


@pytest.mark.usefixtures("seeded")
def test_each_employee_sees_only_their_own_records_and_calls_are_audited(session) -> None:
    mine = tools(session, "neha").call("get_leave_balance", year=2026)
    session.add(
        Ticket(
            user_id=person(session, "arjun").id,
            title="Arjun's laptop",
            description="Broken screen.",
            priority="low",
            status="open",
            idempotency_key="k1",
        )
    )
    session.commit()

    assert {r["leave_type"]: r["used_days"] for r in mine["balances"]}["annual"] == 18
    assert tools(session, "neha").call("get_ticket_status") == {"ok": True, "tickets": []}
    assert len(tools(session, "arjun").call("get_ticket_status")["tickets"]) == 1
    entries = session.scalars(select(AuditLog).where(AuditLog.action.like("mcp.%"))).all()
    assert len(entries) == 3 and all(e.outcome == "success" for e in entries)


@pytest.mark.usefixtures("seeded")
def test_roles_are_rechecked_on_every_call(session) -> None:
    client = tools(session, "neha")
    assert client.call("list_my_leave_requests")["ok"]

    session.execute(delete(UserRole).where(UserRole.user_id == person(session, "neha").id))
    session.commit()

    assert client.call("list_my_leave_requests")["code"] == "forbidden"
    assert session.scalar(select(AuditLog.outcome).where(AuditLog.outcome == "denied"))


@pytest.mark.usefixtures("seeded")
def test_a_deactivated_employee_is_refused(session) -> None:
    person(session, "neha").is_active = False
    session.commit()

    assert tools(session, "neha").call("get_ticket_status")["code"] == "forbidden"


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(
    ("confirmed", "changes", "code"),
    [
        (False, {}, "not_confirmed"),
        (True, {"status": "cancelled"}, "not_pending"),
        (True, {"expires_at": datetime.now(UTC) - timedelta(minutes=1)}, "expired"),
        (True, {"params_hash": "0" * 64}, "integrity_check_failed"),
    ],
)
def test_create_ticket_refuses_without_a_valid_confirmation(
    session, confirmed, changes, code
) -> None:
    action_id = pending(session, "neha", confirmed=confirmed, **changes)

    assert tools(session, "neha").call("create_ticket", action_id=action_id)["code"] == code
    assert ticket_count(session) == 0


@pytest.mark.usefixtures("seeded")
def test_create_ticket_is_owner_only_and_runs_once(session) -> None:
    action_id = pending(session, "neha", confirmed=True)

    assert tools(session, "arjun").call("create_ticket", action_id=action_id)["code"] == "not_found"
    assert tools(session, "neha").call("create_ticket", action_id="nonsense")["code"] == "not_found"
    first = tools(session, "neha").call("create_ticket", action_id=action_id)
    second = tools(session, "neha").call("create_ticket", action_id=action_id)

    assert first["ok"] and first == second
    assert ticket_count(session) == 1


@pytest.mark.usefixtures("seeded")
def test_the_stdio_server_acts_as_the_token_holder(session) -> None:
    token, _ = create_access_token(str(person(session, "neha").id))
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.tools"],
        env={**os.environ, "CORPORA_TOKEN": token},
        cwd=Path(__file__).resolve().parents[1],
    )

    async def call():
        async with Client(stdio_client(server)) as client:
            return await client.call_tool("get_leave_balance", {"year": 2026})

    result = asyncio.run(call())

    assert not result.is_error, json.dumps(result.structured_content)
    assert result.structured_content["ok"]
