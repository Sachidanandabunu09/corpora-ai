"""Administration: accounts, documents and the create-admin command."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import cli
from app.adapters.db.models import User
from app.api.providers import get_embedder
from app.main import app
from app.services.ingestion import ingest_directory
from tests.fakes import FakeEmbedder
from tests.test_auth import auth

MEERA, PRIYA = "meera@nexora.example", "priya@nexora.example"
RAHUL, NEHA = "rahul@nexora.example", "neha@nexora.example"
VIKRAM = "vikram@nexora.example"
PASSWORD = "another-long-password"


def person(session: Session, email: str) -> User:
    session.expire_all()
    return session.scalar(select(User).where(User.email == email))


def new_user(client, session, email=MEERA, **changes):
    body = {
        "email": "new@nexora.example",
        "full_name": "New Person",
        "department": "engineering",
        "password": PASSWORD,
        "manager_id": str(person(session, VIKRAM).id),
        **changes,
    }
    return client.post("/api/v1/users", json=body, headers=auth(client, email))


def patch(client, user_id, email=MEERA, **body):
    return client.patch(f"/api/v1/users/{user_id}", json=body, headers=auth(client, email))


@pytest.mark.usefixtures("seeded")
def test_admin_creates_and_deactivates_accounts(client: TestClient, session: Session) -> None:
    created = new_user(client, session)
    assert created.status_code == 201 and created.json()["roles"] == ["employee"]
    assert "password" not in created.text
    login = {"email": "new@nexora.example", "password": PASSWORD}
    assert client.post("/api/v1/auth/login", json=login).status_code == 200

    assert new_user(client, session).status_code == 409
    assert patch(client, created.json()["id"], is_active=False).status_code == 200
    assert client.post("/api/v1/auth/login", json=login).status_code == 401


@pytest.mark.usefixtures("seeded")
def test_account_rules(client: TestClient, session: Session) -> None:
    meera, vikram, neha = (person(session, e).id for e in (MEERA, VIKRAM, NEHA))
    asha = person(session, "asha@nexora.example").id

    assert new_user(client, session, PRIYA).status_code == 403
    assert new_user(client, session, roles=["root"]).status_code == 422
    assert new_user(client, session, manager_id=str(neha)).status_code == 422
    assert patch(client, meera, roles=["hr_staff"]).status_code == 403
    assert patch(client, meera, is_active=False).status_code == 403
    assert patch(client, asha, manager_id=str(vikram)).status_code == 422
    assert patch(client, neha, roles=["it_support"]).json()["roles"] == ["employee", "it_support"]


@pytest.mark.usefixtures("seeded")
def test_user_list_follows_the_callers_scope(client: TestClient) -> None:
    def emails(email):
        return {u["email"] for u in client.get("/api/v1/users", headers=auth(client, email)).json()}

    assert emails(NEHA) == {NEHA}
    assert emails(VIKRAM) == {VIKRAM, NEHA, "arjun@nexora.example"}
    assert len(emails(MEERA)) == 7


def doc(department="it", visibility="general", text="Restart the router first."):
    return (
        f"---\ntitle: Router help\ndepartment: {department}\nvisibility: {visibility}\n---\n{text}"
    )


@pytest.mark.usefixtures("seeded")
def test_documents_are_uploaded_and_reingested_by_their_department(client, session) -> None:
    ingest_directory(session, FakeEmbedder())
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()

    def upload(email, filename="router.md", content=None):
        return client.post(
            "/api/v1/documents",
            json={"filename": filename, "content": content or doc()},
            headers=auth(client, email),
        )

    try:
        assert upload(NEHA).status_code == 403
        assert upload(MEERA).status_code == 403
        assert upload(PRIYA).status_code == 403
        added = upload(RAHUL)
        assert (added.status_code, added.json()["result"]) == (201, "added")
        changed = upload(RAHUL, content=doc(text="Restart it twice."))
        assert changed.json()["result"] == "updated" and changed.json()["id"] == added.json()["id"]
        assert upload(RAHUL, content=doc(department="hr")).status_code == 403
        # HR cannot take over an IT document by re-uploading it as their own.
        assert upload(PRIYA, content=doc(department="hr")).status_code == 403
        assert upload(RAHUL, content="no front matter here").status_code == 422
        assert upload(RAHUL, filename="../x.md").status_code == 422
    finally:
        app.dependency_overrides.clear()

    def titles(email):
        rows = client.get("/api/v1/documents", headers=auth(client, email)).json()
        return {r["visibility"] for r in rows}

    assert titles(NEHA) == titles(MEERA) == {"general"}
    assert titles(PRIYA) == {"general", "hr"} and titles(RAHUL) == {"general", "it"}


def test_create_admin_command(monkeypatch: pytest.MonkeyPatch, session: Session) -> None:
    typed = iter([PASSWORD, PASSWORD, PASSWORD, PASSWORD, "short", "short", "a" * 12, "b" * 12])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(typed))
    args = ["create-admin", "Boss@nexora.example", "The Boss"]

    assert cli.main(args) == 0
    assert person(session, "boss@nexora.example").is_active
    assert cli.main(args) == 1  # already exists
    assert cli.main(["create-admin", "x@nexora.example", "X"]) == 1  # too short
    assert cli.main(["create-admin", "y@nexora.example", "Y"]) == 1  # mismatch


@pytest.mark.usefixtures("seeded")
def test_documents_can_be_searched_and_read_only_within_visibility(client, session) -> None:
    ingest_directory(session, FakeEmbedder())

    def listed(email, query=""):
        return client.get(f"/api/v1/documents{query}", headers=auth(client, email)).json()

    hidden = next(d for d in listed(PRIYA) if d["visibility"] != "general")
    path = f"/api/v1/documents/{hidden['id']}"
    assert client.get(path, headers=auth(client, PRIYA)).json()["content"]
    assert client.get(path, headers=auth(client, NEHA)).status_code == 404
    found = listed(NEHA, "?q=remote")
    assert found and all(d["visibility"] == "general" for d in found)
    assert listed(NEHA, "?q=zzzz-nothing") == []
