"""Pieces shared by every confirm-before-acting workflow."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from langgraph.types import Command

NEEDS_INPUT, REFUSED, NEEDS_CONFIRMATION = "needs_input", "refused", "needs_confirmation"
DONE, CANCELLED, FAILED = "done", "cancelled", "failed"


class NotWaitingError(Exception):
    """The workflow is not paused at the confirmation gate (already finished or unknown)."""


@dataclass(frozen=True)
class Outcome:
    thread_id: str
    status: str
    reply: str
    draft: dict[str, Any]
    action_id: str | None = None
    summary: str | None = None
    result_id: str | None = None  # the leave request or ticket that was created


def fingerprint(user_id: str, action: str, payload: dict[str, Any]) -> str:
    """Hash of exactly what the employee agreed to; checked again before anything runs."""
    canonical = json.dumps(
        {"action": action, "user_id": user_id, "payload": payload}, sort_keys=True
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def outcome_of(graph: Any, thread_id: str) -> Outcome:
    snapshot = graph.get_state(_config(thread_id))
    values = snapshot.values
    if snapshot.next:  # paused at the confirmation gate
        return Outcome(
            thread_id,
            NEEDS_CONFIRMATION,
            values["summary"] + " Do you want me to submit it?",
            values.get("draft", {}),
            values["action_id"],
            values["summary"],
        )
    return Outcome(
        thread_id,
        values.get("status", FAILED),
        values.get("reply", ""),
        values.get("draft", {}),
        values.get("action_id"),
        None,
        values.get("result_id"),
    )


def start_run(graph: Any, initial_state: dict[str, Any]) -> Outcome:
    thread_id = uuid.uuid4().hex  # one saved workflow per request, so runs never mix
    graph.invoke({**initial_state, "thread_id": thread_id}, _config(thread_id))
    return outcome_of(graph, thread_id)


def resume_run(graph: Any, thread_id: str, *, approved: bool) -> Outcome:
    if not graph.get_state(_config(thread_id)).next:
        raise NotWaitingError(thread_id)
    graph.invoke(Command(resume={"approved": approved}), _config(thread_id))
    return outcome_of(graph, thread_id)


# --- shared workflow steps -------------------------------------------------------------

import uuid as _uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import PendingAction


def create_pending_action(
    session_factory: Callable[[], Session],
    *,
    state: dict[str, Any],
    action_name: str,
    payload: dict[str, Any],
    minutes: int,
) -> str:
    """Save what is about to be confirmed. Safe to run twice for the same workflow."""
    with session_factory() as session:
        action = session.scalar(
            select(PendingAction).where(
                PendingAction.params["thread_id"].astext == state["thread_id"]
            )
        )
        if action is None:
            action = PendingAction(
                user_id=_uuid.UUID(state["user_id"]),
                conversation_id=_uuid.UUID(state["conversation_id"]),
                action=action_name,
                params={"thread_id": state["thread_id"], "payload": payload},
                params_hash=fingerprint(state["user_id"], action_name, payload),
                status="pending",
                expires_at=datetime.now(UTC) + timedelta(minutes=minutes),
            )
            session.add(action)
            audit.record(
                action=f"assistant.{action_name.split('.')[0]}.proposed",
                outcome=audit.SUCCESS,
                target_type="pending_action",
                target_id=str(action.id),
                actor_id=action.user_id,
                session=session,
            )
            session.commit()
        return str(action.id)


def confirm_gate(state: dict[str, Any]) -> dict[str, Any]:
    """Pauses the workflow. It resumes only when the employee answers."""
    decision = interrupt({"action_id": state["action_id"], "summary": state["summary"]})
    return {"approved": bool(isinstance(decision, dict) and decision.get("approved"))}


def route_after_gate(state: dict[str, Any]) -> str:
    return "execute" if state.get("approved") else "cancel"


def make_cancel_node(
    session_factory: Callable[[], Session],
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def cancel(state: dict[str, Any]) -> dict[str, Any]:
        with session_factory() as session:
            action = session.get(PendingAction, _uuid.UUID(state["action_id"]))
            if action.status == "pending":
                action.status = "cancelled"
                audit.record(
                    action=f"assistant.{action.action.split('.')[0]}.cancelled",
                    outcome=audit.SUCCESS,
                    target_type="pending_action",
                    target_id=str(action.id),
                    actor_id=action.user_id,
                    session=session,
                )
                session.commit()
        return {"status": CANCELLED, "reply": "Okay, I have not submitted anything."}

    return cancel


def stop_if_decided(state: dict[str, Any]) -> str:
    return "end" if state.get("status") in (NEEDS_INPUT, REFUSED, FAILED) else "continue"
