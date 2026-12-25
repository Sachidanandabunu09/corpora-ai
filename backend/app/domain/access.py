"""Access-request rules. Pure Python.

Path: pending_manager -> pending_it -> fulfilled, and either step may reject.
"""

PENDING_MANAGER, PENDING_IT = "pending_manager", "pending_it"
FULFILLED, REJECTED = "fulfilled", "rejected"
OPEN_STATUSES = (PENDING_MANAGER, PENDING_IT)
STATUSES = (PENDING_MANAGER, PENDING_IT, FULFILLED, REJECTED)

STATUS_TEXT = {
    PENDING_MANAGER: "waiting for your manager",
    PENDING_IT: "approved, waiting for IT",
    FULFILLED: "access granted",
    REJECTED: "rejected",
}


class AccessRuleError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def clean_text(resource: str, justification: str) -> tuple[str, str]:
    """Trimmed values, with runs of spaces collapsed in the resource name."""
    resource = " ".join(resource.split())
    justification = justification.strip()
    if not 2 <= len(resource) <= 120:
        raise AccessRuleError("invalid_resource", "Name the system or resource (2 to 120 letters).")
    if not 5 <= len(justification) <= 1000:
        raise AccessRuleError("invalid_justification", "Say why you need it (5 to 1000 letters).")
    return resource, justification
