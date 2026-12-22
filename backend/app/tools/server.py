"""The MCP server: a few HR and IT operations, each bound to one signed-in employee.

Whoever builds the server says who the employee is (from a login token). No tool takes a
user ID, so a model or an MCP client cannot act as somebody else. Every call reloads the
employee's roles, checks the permission and writes an audit entry. The only write,
`create_ticket`, takes the ID of an action the employee has already confirmed, never the
ticket's contents.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from mcp.server.mcpserver import MCPServer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import LeaveRequest, PendingAction, Ticket, User, UserRole
from app.agents.common import fingerprint
from app.core import clock
from app.domain.permissions import scope_for
from app.domain.tickets import TicketRuleError
from app.services import leave as leave_service
from app.services import tickets as ticket_service

Result = dict[str, Any]


def _refusal(code: str, message: str) -> Result:
    return {"ok": False, "code": code, "message": message}


def build_server(session_factory: Callable[[], Session], user_id: uuid.UUID) -> MCPServer:
    server = MCPServer("corpora-ai", log_level="WARNING")

    def guarded(tool: str, permission: str, work: Callable[[Session, User], Result]) -> Result:
        with session_factory() as session:
            user = session.get(User, user_id)
            roles = session.scalars(select(UserRole.role).where(UserRole.user_id == user_id))
            allowed = bool(user and user.is_active) and scope_for(list(roles), permission)
            result = (
                work(session, user)
                if allowed
                else _refusal("forbidden", "You do not have access to that.")
            )
        if result["ok"]:
            outcome = audit.SUCCESS
        else:
            outcome = audit.DENIED if result["code"] == "forbidden" else audit.FAILURE
        audit.record(
            action=f"mcp.{tool}",
            outcome=outcome,
            target_type="mcp_tool",
            target_id=tool,
            actor_id=user_id if user else None,
            details={"permission": permission},
        )
        return result

    @server.tool()
    def get_leave_balance(year: int | None = None) -> Result:
        """The signed-in employee's leave balances for a year (default: this year)."""

        def work(session: Session, user: User) -> Result:
            wanted = year or clock.today().year
            rows = leave_service.balances(session, user.id, wanted)
            return {
                "ok": True,
                "year": wanted,
                "balances": [
                    {
                        "leave_type": r.leave_type,
                        "total_days": r.total_days,
                        "used_days": r.used_days,
                        "pending_days": r.pending_days,
                        "available_days": r.available_days,
                    }
                    for r in rows
                ],
            }

        return guarded("get_leave_balance", "leave_balance:read", work)

    @server.tool()
    def list_my_leave_requests() -> Result:
        """The signed-in employee's five latest leave requests."""

        def work(session: Session, user: User) -> Result:
            rows = session.scalars(
                select(LeaveRequest)
                .where(LeaveRequest.user_id == user.id)
                .order_by(LeaveRequest.created_at.desc())
                .limit(5)
            )
            return {
                "ok": True,
                "requests": [
                    {
                        "leave_type": r.leave_type,
                        "start_date": r.start_date.isoformat(),
                        "end_date": r.end_date.isoformat(),
                        "days": r.days,
                        "status": r.status,
                    }
                    for r in rows
                ],
            }

        return guarded("list_my_leave_requests", "leave:read", work)

    @server.tool()
    def get_ticket_status() -> Result:
        """The signed-in employee's five latest IT tickets and their status."""

        def work(session: Session, user: User) -> Result:
            rows = session.scalars(
                select(Ticket)
                .where(Ticket.user_id == user.id)
                .order_by(Ticket.created_at.desc())
                .limit(5)
            )
            return {
                "ok": True,
                "tickets": [
                    {
                        "id": str(t.id),
                        "title": t.title,
                        "priority": t.priority,
                        "status": t.status,
                    }
                    for t in rows
                ],
            }

        return guarded("get_ticket_status", "ticket:read", work)

    @server.tool()
    def create_ticket(action_id: str) -> Result:
        """Raise the IT ticket described by an action the employee has confirmed."""

        def work(session: Session, user: User) -> Result:
            try:
                wanted = uuid.UUID(action_id)
            except ValueError:
                return _refusal("not_found", "No such pending action.")
            action = session.get(PendingAction, wanted, with_for_update=True)
            if action is None or action.user_id != user.id or action.action != "ticket.create":
                return _refusal("not_found", "No such pending action.")
            if "confirmed_at" not in action.params:
                return _refusal("not_confirmed", "The employee has not confirmed this yet.")
            if action.status not in ("pending", "executed"):
                return _refusal("not_pending", f"This action is already {action.status}.")
            confirmed_at = datetime.fromisoformat(action.params["confirmed_at"]).astimezone(UTC)
            if confirmed_at > action.expires_at:
                return _refusal("expired", "This confirmation has expired. Please ask again.")
            ticket = action.params["payload"]
            if fingerprint(str(user.id), action.action, ticket) != action.params_hash:
                return _refusal(
                    "integrity_check_failed", "This action no longer matches what was confirmed."
                )
            try:
                created = ticket_service.create(
                    session,
                    user,
                    title=ticket["title"],
                    description=ticket["description"],
                    priority=ticket["priority"],
                    idempotency_key=f"assistant-{action.id}",  # one confirmation, one ticket
                )
            except TicketRuleError as error:
                return _refusal(error.code, error.message)
            action.status = "executed"
            session.commit()
            return {"ok": True, "ticket_id": str(created.ticket.id)}

        return guarded("create_ticket", "ticket:create", work)

    return server
