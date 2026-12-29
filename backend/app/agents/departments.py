"""The HR agent and the IT agent: the tools each department's requests may use.

Each agent only handles its own routes and only through the same permission-checked
services the API uses. Balance and status lookups go through the MCP tools. They return plain
results for the chat to show.
"""

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db.models import AccessRequest, User
from app.agents.access_graph import start_access_run
from app.agents.leave_graph import start_leave_run
from app.agents.ticket_graph import start_ticket_run
from app.domain.access import STATUS_TEXT
from app.domain.answering import Citation
from app.domain.routing import TASK_OF_ROUTE
from app.tools.client import ToolClient

WAITING = ("needs_input", "needs_confirmation")


@dataclass
class AgentContext:
    session: Session
    user: User
    conversation_id: uuid.UUID
    message: str
    draft: dict[str, Any] | None
    today: date
    leave_graph: Callable[[], Any]
    ticket_graph: Callable[[], Any]
    tools: Callable[[], ToolClient]
    access_graph: Callable[[], Any]


@dataclass
class AgentReply:
    status: str
    reply: str
    task: str | None = None  # set while the person is in the middle of a task
    draft: dict[str, Any] = field(default_factory=dict)
    action_id: str | None = None
    summary: str | None = None
    result_id: str | None = None
    citations: list[Citation] = field(default_factory=list)


def _day(value: str) -> str:
    return date.fromisoformat(value).strftime("%a %d %b %Y")


def _requested_leave_year(message: str, default_year: int) -> int:
    """Use an explicitly mentioned calendar year; otherwise use the current year."""
    match = re.search(r"(?<!\d)(20\d{2})(?!\d)", message)
    return int(match.group(1)) if match else default_year


def handle_hr(route: str, ctx: AgentContext) -> AgentReply:
    if route == "leave_request":
        outcome = start_leave_run(
            ctx.leave_graph(),
            user_id=ctx.user.id,
            conversation_id=ctx.conversation_id,
            message=ctx.message,
            draft=ctx.draft,
            today=ctx.today,
        )
        task = TASK_OF_ROUTE[route] if outcome.status in WAITING else None
        return AgentReply(
            outcome.status,
            outcome.reply,
            task,
            outcome.draft,
            outcome.action_id,
            outcome.summary,
            outcome.result_id,
        )
    if route == "leave_balance":
        year = _requested_leave_year(ctx.message, ctx.today.year)
        data = ctx.tools().call("get_leave_balance", year=year)
        if not data["ok"]:
            return AgentReply("refused", data["message"])
        if not data["balances"]:
            return AgentReply("answered", f"You have no leave balances for {year}.")
        lines = [
            f"{r['leave_type'].capitalize()} leave: {r['available_days']} of {r['total_days']} days "
            f"available ({r['used_days']} used, {r['pending_days']} waiting for approval)."
            for r in data["balances"]
        ]
        return AgentReply("answered", f"Your leave for {year}:\n" + "\n".join(lines))
    if route == "leave_status":
        data = ctx.tools().call("list_my_leave_requests")
        if not data["ok"]:
            return AgentReply("refused", data["message"])
        if not data["requests"]:
            return AgentReply("answered", "You have no leave requests yet.")
        lines = [
            f"{_day(r['start_date'])} to {_day(r['end_date'])}: {r['leave_type']}, {r['days']} "
            f"working day{'s' if r['days'] != 1 else ''}, {r['status']}."
            for r in data["requests"]
        ]
        return AgentReply("answered", "Your latest leave requests:\n" + "\n".join(lines))
    raise ValueError(f"The HR agent does not handle {route}")


def handle_it(route: str, ctx: AgentContext) -> AgentReply:
    if route == "ticket_create":
        outcome = start_ticket_run(
            ctx.ticket_graph(),
            user_id=ctx.user.id,
            conversation_id=ctx.conversation_id,
            message=ctx.message,
            draft=ctx.draft,
        )
        task = TASK_OF_ROUTE[route] if outcome.status in WAITING else None
        return AgentReply(
            outcome.status,
            outcome.reply,
            task,
            outcome.draft,
            outcome.action_id,
            outcome.summary,
            outcome.result_id,
        )
    if route == "ticket_status":
        data = ctx.tools().call("get_ticket_status")
        if not data["ok"]:
            return AgentReply("refused", data["message"])
        if not data["tickets"]:
            return AgentReply("answered", "You have no IT tickets yet.")
        lines = [
            f"{t['title']}: {t['priority']} priority, {t['status'].replace('_', ' ')}."
            for t in data["tickets"]
        ]
        return AgentReply("answered", "Your latest IT tickets:\n" + "\n".join(lines))
    if route == "access_request":
        outcome = start_access_run(
            ctx.access_graph(),
            user_id=ctx.user.id,
            conversation_id=ctx.conversation_id,
            message=ctx.message,
            draft=ctx.draft,
        )
        task = TASK_OF_ROUTE[route] if outcome.status in WAITING else None
        return AgentReply(
            outcome.status,
            outcome.reply,
            task,
            outcome.draft,
            outcome.action_id,
            outcome.summary,
            outcome.result_id,
        )
    if route == "access_status":
        requests = ctx.session.scalars(
            select(AccessRequest)
            .where(AccessRequest.user_id == ctx.user.id)
            .order_by(AccessRequest.created_at.desc())
            .limit(5)
        ).all()
        if not requests:
            return AgentReply("answered", "You have no access requests yet.")
        lines = [f"{r.resource}: {STATUS_TEXT[r.status]}." for r in requests]
        return AgentReply("answered", "Your latest access requests:\n" + "\n".join(lines))
    raise ValueError(f"The IT agent does not handle {route}")
