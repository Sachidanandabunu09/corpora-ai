import uuid

import pytest

from tests.test_auth import auth

MEERA, NEHA = "meera@nexora.example", "neha@nexora.example"


@pytest.mark.usefixtures("seeded")
def test_directory_shows_work_details_to_any_employee(client) -> None:
    people = client.get("/api/v1/directory", headers=auth(client, NEHA)).json()
    neha = next(p for p in people if p["email"] == NEHA)
    assert neha["manager"] == "Vikram Shah"
    assert "roles" not in neha and len(people) == 7


@pytest.mark.usefixtures("seeded")
def test_only_an_administrator_publishes_announcements(client) -> None:
    def publish(email):
        return client.post(
            "/api/v1/announcements",
            json={"title": "Maintenance", "body": "VPN is down on Sunday."},
            headers={**auth(client, email), "Idempotency-Key": str(uuid.uuid4())},
        )

    assert publish(NEHA).status_code == 403
    assert publish(MEERA).status_code == 201
    assert len(client.get("/api/v1/announcements", headers=auth(client, NEHA)).json()) == 1


@pytest.mark.usefixtures("seeded")
def test_a_new_account_starts_with_leave_balances(client) -> None:
    password = "another-long-password"
    created = client.post(
        "/api/v1/users",
        json={
            "email": "new@nexora.example",
            "full_name": "New Person",
            "department": "engineering",
            "password": password,
            "roles": ["employee"],
        },
        headers=auth(client, MEERA),
    )
    assert created.status_code == 201
    token = client.post(
        "/api/v1/auth/login", json={"email": "new@nexora.example", "password": password}
    ).json()["access_token"]
    rows = client.get("/api/v1/leave/balances", headers={"Authorization": f"Bearer {token}"}).json()
    assert sorted(r["total_days"] for r in rows) == [7, 10, 20]
