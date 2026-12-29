import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.adapters.db.models import AuditLog, LeaveBalance, LeaveRequest, User
from app.core import clock
from app.domain.leave import COMPANY_HOLIDAYS, LeaveRuleError, check_dates, working_days
from tests.test_auth import auth

TODAY = date(2027, 1, 4)  # a Monday
NEHA, VIKRAM, ARJUN, ASHA, PRIYA, MEERA = (
    f"{n}@nexora.example" for n in ("neha", "vikram", "arjun", "asha", "priya", "meera")
)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "today", lambda: TODAY)


def apply(
    client,
    email=NEHA,
    start="2027-01-11",
    end="2027-01-15",
    leave_type="annual",
    key=None,
    reason=None,
):
    headers = {**auth(client, email), "Idempotency-Key": key or uuid.uuid4().hex}
    body = {"leave_type": leave_type, "start_date": start, "end_date": end, "reason": reason}
    return client.post("/api/v1/leave/requests", json=body, headers=headers)


def decide(client, request_id, email=VIKRAM, decision="approve"):
    return client.post(
        f"/api/v1/leave/requests/{request_id}/decision",
        json={"decision": decision},
        headers=auth(client, email),
    )


def balance(client, email=NEHA, leave_type="annual", **params):
    rows = client.get("/api/v1/leave/balances", params=params, headers=auth(client, email)).json()
    return next(r for r in rows if r["leave_type"] == leave_type)


def test_working_days_skip_weekends_and_holidays() -> None:
    assert working_days(date(2027, 1, 11), date(2027, 1, 15)) == 5
    assert working_days(date(2027, 1, 15), date(2027, 1, 18)) == 2  # Friday to Monday
    assert working_days(date(2027, 1, 25), date(2027, 1, 27)) == 2  # Tuesday 26th is a holiday
    assert working_days(date(2027, 1, 16), date(2027, 1, 17)) == 0


@pytest.mark.parametrize(
    ("leave_type", "start", "end", "code"),
    [
        ("annual", date(2027, 1, 8), date(2027, 1, 8), "notice_too_short"),
        ("annual", date(2026, 12, 31), date(2026, 12, 31), "past_date"),
        ("casual", date(2027, 1, 5), date(2027, 1, 7), "casual_limit"),
        ("casual", date(2026, 12, 31), date(2026, 12, 31), "past_date"),
        ("sick", date(2026, 12, 20), date(2026, 12, 21), "past_date"),
        ("annual", date(2027, 1, 12), date(2027, 1, 11), "invalid_dates"),
        ("annual", date(2027, 12, 30), date(2028, 1, 5), "cross_year"),
        ("annual", date(2027, 1, 16), date(2027, 1, 17), "no_working_days"),
        ("unpaid", date(2027, 1, 12), date(2027, 1, 12), "invalid_leave_type"),
    ],
)
def test_leave_rules_reject_bad_requests(leave_type, start, end, code) -> None:
    with pytest.raises(LeaveRuleError) as error:
        check_dates(leave_type, start, end, TODAY)
    assert error.value.code == code


def test_leave_rules_accept_good_requests_and_warn_about_certificates() -> None:
    assert check_dates("casual", TODAY, TODAY, TODAY).days == 1
    assert check_dates("sick", date(2026, 12, 29), date(2026, 12, 29), TODAY).days == 1
    long_sick = check_dates("sick", date(2027, 1, 4), date(2027, 1, 7), TODAY)
    assert long_sick.days == 4 and "medical certificate" in long_sick.warnings[0]


@pytest.mark.usefixtures("seeded")
def test_apply_creates_a_pending_request_and_reserves_days(client: TestClient) -> None:
    response = apply(client, reason="Family trip")

    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["days"], body["duplicate"]) == ("pending", 5, False)
    assert balance(client, year=2027) == {
        "leave_type": "annual",
        "year": 2027,
        "total_days": 20,
        "used_days": 0,
        "pending_days": 5,
        "available_days": 15,
    }


@pytest.mark.usefixtures("seeded")
def test_rules_are_enforced_through_the_api(client: TestClient) -> None:
    assert (
        apply(client, start="2027-01-08", end="2027-01-08").json()["error"]["code"]
        == "notice_too_short"
    )
    too_long = apply(client, start="2027-01-11", end="2027-02-12")  # 24 working days
    assert (
        too_long.status_code == 409 and too_long.json()["error"]["code"] == "balance_insufficient"
    )
    assert (
        apply(client, leave_type="casual", start="2027-01-05", end="2027-01-07").status_code == 422
    )
    assert (
        apply(client, start="2027-12-30", end="2028-01-05").json()["error"]["code"] == "cross_year"
    )


@pytest.mark.usefixtures("seeded")
def test_overlapping_requests_are_rejected_but_adjacent_ones_are_fine(client: TestClient) -> None:
    assert apply(client).status_code == 201

    overlap = apply(client, start="2027-01-13", end="2027-01-20")
    assert overlap.status_code == 409 and overlap.json()["error"]["code"] == "overlap"
    assert apply(client, start="2027-01-18", end="2027-01-19").status_code == 201


@pytest.mark.usefixtures("seeded")
def test_same_key_and_request_is_not_duplicated(client: TestClient, session: Session) -> None:
    first = apply(client, key="repeat-key-1")
    second = apply(client, key="repeat-key-1")

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json()["id"] == first.json()["id"] and second.json()["duplicate"] is True
    assert len(session.scalars(select(LeaveRequest)).all()) == 1
    different = apply(client, key="repeat-key-1", end="2027-01-14")
    assert (
        different.status_code == 409
        and different.json()["error"]["code"] == "idempotency_key_reused"
    )


@pytest.mark.usefixtures("seeded")
def test_idempotency_key_is_required(client: TestClient) -> None:
    body = {"leave_type": "annual", "start_date": "2027-01-11", "end_date": "2027-01-15"}

    response = client.post("/api/v1/leave/requests", json=body, headers=auth(client))

    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_input"


@pytest.mark.usefixtures("seeded")
def test_someone_without_a_manager_cannot_apply(client: TestClient) -> None:
    response = apply(client, email=ASHA)

    assert response.status_code == 422 and response.json()["error"]["code"] == "no_approver"


@pytest.mark.usefixtures("seeded")
def test_manager_approval_updates_the_balance_and_audit_log(
    client: TestClient, session: Session
) -> None:
    request_id = apply(client).json()["id"]

    response = decide(client, request_id)

    assert response.status_code == 200
    assert response.json()["status"] == "approved" and response.json()["decided_at"]
    assert (
        balance(client, year=2027)["used_days"] == 5
        and balance(client, year=2027)["pending_days"] == 0
    )
    entry = session.scalar(select(AuditLog).where(AuditLog.action == "leave.decision"))
    assert entry.outcome == "success" and entry.details["decision"] == "approved"
    again = decide(client, request_id)
    assert again.status_code == 409 and again.json()["error"]["code"] == "not_pending"


@pytest.mark.usefixtures("seeded")
def test_rejection_releases_the_reserved_days(client: TestClient) -> None:
    request_id = apply(client).json()["id"]

    assert decide(client, request_id, decision="reject").json()["status"] == "rejected"
    assert balance(client, year=2027)["available_days"] == 20


@pytest.mark.usefixtures("seeded")
def test_only_the_direct_manager_can_decide(client: TestClient, session: Session) -> None:
    request_id = apply(client).json()["id"]

    assert decide(client, request_id, email=NEHA).status_code == 403  # employees cannot approve
    assert decide(client, request_id, email=PRIYA).status_code == 403  # HR cannot approve
    outsider = decide(client, request_id, email=ASHA)  # a manager, but not Neha's
    assert outsider.status_code == 404
    assert session.scalar(select(LeaveRequest)).status == "pending"
    denied = session.scalars(select(AuditLog).where(AuditLog.outcome == "denied")).all()
    assert len(denied) == 3


@pytest.mark.usefixtures("seeded")
def test_nobody_decides_on_their_own_request(client: TestClient) -> None:
    request_id = apply(client, email=VIKRAM).json()["id"]  # a manager's leave goes to Asha

    response = decide(client, request_id, email=VIKRAM)

    assert response.status_code == 403 and "own request" in response.json()["error"]["message"]
    assert decide(client, request_id, email=ASHA).status_code == 200


@pytest.mark.usefixtures("seeded")
def test_balance_is_checked_again_at_approval(client: TestClient, session: Session) -> None:
    first = apply(client, start="2027-01-11", end="2027-01-29").json()  # 14 days
    assert apply(client, start="2027-02-01", end="2027-02-08").status_code == 201  # 6 more days
    session.execute(
        update(LeaveBalance)
        .where(
            LeaveBalance.year == 2027,
            LeaveBalance.leave_type == "annual",
            LeaveBalance.user_id == first["user_id"],
        )
        .values(used_days=10)
    )
    session.commit()

    response = decide(client, first["id"])

    assert (
        response.status_code == 409 and response.json()["error"]["code"] == "balance_insufficient"
    )
    assert (
        session.scalar(select(LeaveRequest).where(LeaveRequest.id == first["id"])).status
        == "pending"
    )


@pytest.mark.usefixtures("seeded")
def test_cancel_only_by_the_owner_and_only_while_pending(client: TestClient) -> None:
    request_id = apply(client).json()["id"]
    cancel = f"/api/v1/leave/requests/{request_id}/cancel"

    assert client.post(cancel, headers=auth(client, ARJUN)).status_code == 404
    assert client.post(cancel, headers=auth(client, NEHA)).json()["status"] == "cancelled"
    assert balance(client, year=2027)["available_days"] == 20
    assert client.post(cancel, headers=auth(client, NEHA)).status_code == 409
    approved = apply(client, start="2027-02-01", end="2027-02-02").json()["id"]
    decide(client, approved)
    assert (
        client.post(
            f"/api/v1/leave/requests/{approved}/cancel", headers=auth(client, NEHA)
        ).status_code
        == 409
    )


@pytest.mark.usefixtures("seeded")
def test_lists_follow_the_scope_of_each_role(client: TestClient) -> None:
    apply(client, email=NEHA)
    apply(client, email=ARJUN)
    apply(client, email=VIKRAM)

    def owners(email: str) -> int:
        return len(client.get("/api/v1/leave/requests", headers=auth(client, email)).json())

    assert owners(NEHA) == 1  # own only
    assert owners(VIKRAM) == 3  # own and both reports
    assert owners(ASHA) == 1  # Vikram is Asha's report, Neha and Arjun are not
    assert owners(PRIYA) == 3  # HR sees everything
    assert owners(MEERA) == 0  # system admin has only employee scope
    pending = client.get(
        "/api/v1/leave/requests?status=approved", headers=auth(client, PRIYA)
    ).json()
    assert pending == []


@pytest.mark.usefixtures("seeded")
def test_balances_of_other_people_need_team_or_wider_scope(
    client: TestClient, session: Session
) -> None:
    neha = session.scalar(select(User).where(User.email == NEHA))
    arjun = session.scalar(select(User).where(User.email == ARJUN))

    assert balance(client, email=VIKRAM, year=2027, user_id=str(neha.id))["total_days"] == 20
    assert balance(client, email=PRIYA, year=2027, user_id=str(neha.id))["total_days"] == 20
    peer = client.get(
        "/api/v1/leave/balances", params={"user_id": str(arjun.id)}, headers=auth(client, NEHA)
    )
    assert peer.status_code == 404
    unknown = client.get(
        "/api/v1/leave/balances", params={"user_id": str(uuid.uuid4())}, headers=auth(client, PRIYA)
    )
    assert unknown.status_code == 404
    assert client.get("/api/v1/leave/balances").status_code == 401


@pytest.mark.usefixtures("seeded")
def test_leave_list_names_the_requester_and_the_decider(client: TestClient) -> None:
    neha, vikram = "neha@nexora.example", "vikram@nexora.example"
    day = date.today() + timedelta(days=30)
    while day.weekday() >= 5 or day in COMPANY_HOLIDAYS:
        day += timedelta(days=1)

    applied = client.post(
        "/api/v1/leave/requests",
        json={"leave_type": "sick", "start_date": str(day), "end_date": str(day)},
        headers={**auth(client, neha), "Idempotency-Key": str(uuid.uuid4())},
    )
    assert applied.status_code == 201, applied.text
    client.post(
        f"/api/v1/leave/requests/{applied.json()['id']}/decision",
        json={"decision": "approve"},
        headers=auth(client, vikram),
    )
    rows = client.get("/api/v1/leave/requests", headers=auth(client, neha)).json()
    row = next(r for r in rows if r["id"] == applied.json()["id"])
    assert (row["requester"], row["decider"]) == ("Neha Verma", "Vikram Shah")
