import re
from pathlib import Path
from uuid import uuid4

import pytest

from app.domain.permissions import (
    MATRIX,
    ROLES,
    Scope,
    can_act_on,
    effective_permissions,
    scope_for,
)

MATRIX_FILE = Path(__file__).resolve().parents[2] / "docs" / "permission-matrix.md"
SCOPES = {"own": Scope.OWN, "team": Scope.TEAM, "all": Scope.ALL}


def parse_matrix_file() -> dict[str, dict[str, Scope]]:
    assert MATRIX_FILE.exists(), f"Missing {MATRIX_FILE}"
    columns: list[str] = []
    parsed: dict[str, dict[str, Scope]] = {}
    for line in MATRIX_FILE.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells[0] == "Permission":
            columns = cells[1:]
        elif match := re.match(r"`([a-z_]+:[a-z_]+)`", cells[0]):
            parsed[match.group(1)] = {
                role: SCOPES[value]
                for role, value in zip(columns, cells[1:], strict=True)
                if value != "-"
            }
    return parsed


def test_code_matches_the_approved_matrix_document() -> None:
    assert parse_matrix_file() == MATRIX


def test_widest_scope_wins() -> None:
    assert scope_for(["employee"], "leave:read") is Scope.OWN
    assert scope_for(["employee", "manager"], "leave:read") is Scope.TEAM
    assert scope_for(["employee", "manager", "hr_staff"], "leave:read") is Scope.ALL


def test_unknown_permissions_and_roles_are_denied() -> None:
    assert scope_for(["employee"], "leave:delete") is None
    assert scope_for(["janitor"], "policy:read") is None
    assert scope_for([], "policy:read") is None


def test_system_admin_sees_only_own_leave_and_no_restricted_documents() -> None:
    granted = effective_permissions(["employee", "system_admin"])

    assert granted["leave:read"] is Scope.OWN
    assert granted["leave_balance:read"] is Scope.OWN
    assert "hr_doc:read" not in granted
    assert "it_doc:read" not in granted


def test_every_role_can_read_general_policies() -> None:
    for role in ROLES:
        assert scope_for([role], "policy:read") is Scope.ALL


def test_scope_checks_on_records() -> None:
    me, report, stranger, boss = uuid4(), uuid4(), uuid4(), uuid4()

    assert can_act_on("leave:read", Scope.OWN, actor_id=me, target_user_id=me)
    assert not can_act_on("leave:read", Scope.OWN, actor_id=me, target_user_id=report)
    assert can_act_on(
        "leave:read", Scope.TEAM, actor_id=me, target_user_id=report, target_manager_id=me
    )
    assert not can_act_on(
        "leave:read", Scope.TEAM, actor_id=me, target_user_id=stranger, target_manager_id=boss
    )
    assert can_act_on("leave:read", Scope.ALL, actor_id=me, target_user_id=stranger)
    assert not can_act_on("leave:read", None, actor_id=me, target_user_id=me)


@pytest.mark.parametrize("permission", ["leave:approve", "access:approve", "access:fulfil"])
def test_nobody_decides_on_their_own_request(permission: str) -> None:
    me = uuid4()

    assert not can_act_on(permission, Scope.ALL, actor_id=me, target_user_id=me)
    assert can_act_on(permission, Scope.ALL, actor_id=me, target_user_id=uuid4())
