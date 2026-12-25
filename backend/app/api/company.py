"""The people directory and company announcements."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.adapters.db import audit
from app.adapters.db.models import Announcement, User
from app.api.access import Access, require_permission
from app.api.deps import CurrentUserDep, SessionDep
from app.core.errors import ApiError

router = APIRouter()
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
# Publishing belongs to whoever administers accounts.
Publisher = Annotated[Access, Depends(require_permission("user:manage"))]


class Person(BaseModel):
    """Work details only: no roles, status or leave records."""

    id: uuid.UUID
    full_name: str
    email: str
    department: str
    designation: str | None
    manager: str | None


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=3, max_length=2000)


class AnnouncementOut(AnnouncementIn):
    id: uuid.UUID
    created_at: datetime


@router.get("/directory")
def directory(session: SessionDep, current: CurrentUserDep) -> list[Person]:
    """Every signed-in employee may see active colleagues."""
    users = session.scalars(select(User).order_by(User.full_name)).all()
    names = {u.id: u.full_name for u in users}
    return [
        Person(
            id=u.id,
            full_name=u.full_name,
            email=u.email,
            department=u.department,
            designation=u.designation,
            manager=names.get(u.manager_id),
        )
        for u in users
        if u.is_active
    ]


@router.get("/announcements")
def list_announcements(session: SessionDep, current: CurrentUserDep) -> list[AnnouncementOut]:
    rows = session.scalars(select(Announcement).order_by(Announcement.created_at.desc()).limit(50))
    return [AnnouncementOut.model_validate(r, from_attributes=True) for r in rows]


@router.post("/announcements", status_code=201)
def publish(
    body: AnnouncementIn,
    response: Response,
    session: SessionDep,
    access: Publisher,
    idempotency_key: Key,
) -> AnnouncementOut:
    author = access.current.user.id
    row = session.scalar(
        select(Announcement).where(
            Announcement.author_id == author, Announcement.idempotency_key == idempotency_key
        )
    )
    if row:
        if (row.title, row.body) != (body.title, body.body):
            raise ApiError(409, "key_reused", "That request key was already used.")
        response.status_code = 200
    else:
        row = Announcement(author_id=author, idempotency_key=idempotency_key, **body.model_dump())
        session.add(row)
        session.flush()
        audit.record(
            action="announcement.publish",
            outcome=audit.SUCCESS,
            target_type="announcement",
            target_id=str(row.id),
            actor_id=author,
            session=session,
        )
        session.commit()
    return AnnouncementOut.model_validate(row, from_attributes=True)


@router.delete("/announcements/{announcement_id}", status_code=204)
def remove(announcement_id: uuid.UUID, session: SessionDep, access: Publisher) -> None:
    row = session.get(Announcement, announcement_id)
    if row is None:
        raise ApiError(404, "not_found", "No such announcement.")
    session.delete(row)
    audit.record(
        action="announcement.remove",
        outcome=audit.SUCCESS,
        target_type="announcement",
        target_id=str(announcement_id),
        actor_id=access.current.user.id,
        session=session,
    )
    session.commit()
