"""Where a chat message can go, and who may go there. Pure Python."""

ROUTES = (
    "leave_request",
    "leave_balance",
    "leave_status",
    "ticket_create",
    "ticket_status",
    "access_request",
    "access_status",
    "knowledge",
    "unclear",
)

# The permission needed before a route may run for someone.
ROUTE_PERMISSIONS = {
    "leave_request": "leave:create",
    "leave_balance": "leave_balance:read",
    "leave_status": "leave:read",
    "ticket_create": "ticket:create",
    "ticket_status": "ticket:read",
    "access_request": "access:request",
    "access_status": "access:request",
    "knowledge": "policy:read",
    "unclear": "policy:read",
}

DEPARTMENTS = {
    "leave_request": "hr",
    "leave_balance": "hr",
    "leave_status": "hr",
    "ticket_create": "it",
    "ticket_status": "it",
    "access_request": "it",
    "access_status": "it",
    "knowledge": "general",
    "unclear": "general",
}

# Tasks that can be in progress across several messages.
TASK_OF_ROUTE = {"leave_request": "leave", "ticket_create": "ticket", "access_request": "access"}

# Confirmation is never decided by a model. Only these exact replies count, and only when
# an action is waiting for the employee.
CONFIRM_WORDS = frozenset(
    {"yes", "y", "confirm", "confirmed", "yes please", "go ahead", "submit it"}
)
CANCEL_WORDS = frozenset({"no", "n", "cancel", "never mind", "nevermind", "stop", "dont", "don't"})

HELP_TEXT = (
    "I can answer questions about company policies, help with leave (apply, check your "
    "balance or the status of a request), raise IT tickets and request access to systems. What would you like to do?"
)


def shortcut(message: str) -> str | None:
    """'confirm', 'cancel' or None. Exact match after trimming, so nothing is guessed."""
    cleaned = message.strip().lower().rstrip(".!")
    if cleaned in CONFIRM_WORDS:
        return "confirm"
    if cleaned in CANCEL_WORDS:
        return "cancel"
    return None


def valid_route(value: object) -> str | None:
    return value if isinstance(value, str) and value in ROUTES else None
