"""Minimal administration: user accounts, and company documents."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.db import audit
from app.adapters.db.models import Document, DocumentChunk, User, UserRole
from app.adapters.db.scoping import visible_user_filter
from app.api.access import Access, require_permission
from app.api.deps import CurrentUser, CurrentUserDep, SessionDep
from app.api.providers import get_embedder
from app.core.errors import ApiError
from app.domain.documents import DocumentFormatError, parse_document
from app.domain.permissions import scope_for
from app.domain.ports import Embedder, ProviderError
from app.domain.retrieval import allowed_visibilities
from app.services import users as user_service
from app.services.ingestion import ingest_document

router = APIRouter()

# Who may manage a document, by the department that owns it and by who may read it.
MANAGE_PERMISSIONS = {"hr": "hr_doc:manage", "it": "it_doc:manage"}


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    department: str
    manager_id: uuid.UUID | None
    is_active: bool
    roles: list[str]


class UserIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    full_name: str = Field(min_length=1, max_length=120)
    department: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=12, max_length=256)
    roles: list[str] = Field(default_factory=list, max_length=5)
    manager_id: uuid.UUID | None = None


class UserPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    department: str | None = Field(default=None, min_length=1, max_length=60)
    manager_id: uuid.UUID | None = None
    is_active: bool | None = None
    designation: str | None = Field(default=None, min_length=1, max_length=80)
    roles: list[str] | None = Field(default=None, max_length=5)


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    source_path: str
    department: str
    visibility: str
    version: int
    is_current: bool


class UploadBody(BaseModel):
    filename: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,90}\.md$")
    content: str = Field(min_length=10, max_length=100_000)


class UploadOut(DocumentOut):
    result: str  # added, updated or unchanged
    chunks_written: int


def _user_out(session: Session, user: User) -> UserOut:
    roles = session.scalars(select(UserRole.role).where(UserRole.user_id == user.id))
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        department=user.department,
        manager_id=user.manager_id,
        is_active=user.is_active,
        roles=sorted(roles),
    )


def _rule(error: user_service.UserRuleError) -> ApiError:
    return ApiError(error.status_code, error.code, error.message)


@router.get("/users")
def list_users(
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("profile:read"))],
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[UserOut]:
    query = (
        select(User)
        .where(visible_user_filter(access.current.user.id, access.scope, User.id))
        .order_by(User.email)
        .limit(limit)
    )
    return [_user_out(session, u) for u in session.scalars(query)]


@router.post("/users", status_code=201)
def create_user(
    body: UserIn,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("user:manage"))],
) -> UserOut:
    try:
        user = user_service.create_user(
            session, **body.model_dump(), actor_id=access.current.user.id
        )
    except user_service.UserRuleError as error:
        raise _rule(error) from None
    return _user_out(session, user)


@router.patch("/users/{user_id}")
def update_user(
    user_id: uuid.UUID,
    body: UserPatch,
    session: SessionDep,
    access: Annotated[Access, Depends(require_permission("user:manage"))],
) -> UserOut:
    user = session.get(User, user_id)
    if user is None:
        raise ApiError(404, "not_found", "No such user.")
    try:
        user_service.update_user(
            session, user, body.model_dump(exclude_unset=True), access.current.user.id
        )
    except user_service.UserRuleError as error:
        raise _rule(error) from None
    return _user_out(session, user)


def _document_out(document: Document) -> DocumentOut:
    return DocumentOut.model_validate(document, from_attributes=True)


def _require_manage(current: CurrentUser, *keys: str) -> None:
    """Every department or restricted visibility involved needs its manage permission."""
    for key in keys:
        permission = MANAGE_PERMISSIONS.get(key)
        if permission and scope_for(current.roles, permission) is None:
            audit.record(
                action=permission,
                outcome=audit.DENIED,
                target_type="document",
                actor_id=current.user.id,
            )
            raise ApiError(403, "forbidden", "You do not have permission to manage this document.")


@router.get("/documents")
def list_documents(
    session: SessionDep,
    current: CurrentUserDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[DocumentOut]:
    query = (
        select(Document)
        .where(Document.visibility.in_(allowed_visibilities(current.roles)))
        .order_by(Document.source_path)
    )
    if q and q.strip():
        term = q.strip()
        in_text = select(DocumentChunk.document_id).where(
            DocumentChunk.content.icontains(term, autoescape=True)
        )
        query = query.where(
            Document.title.icontains(term, autoescape=True) | Document.id.in_(in_text)
        )
    return [_document_out(d) for d in session.scalars(query)]


class DocumentDetail(DocumentOut):
    content: str


@router.get("/documents/{document_id}")
def read_document(
    document_id: uuid.UUID, session: SessionDep, current: CurrentUserDep
) -> DocumentDetail:
    """A document the caller may not read looks exactly like one that does not exist."""
    document = session.get(Document, document_id)
    if document is None or document.visibility not in allowed_visibilities(current.roles):
        raise ApiError(404, "not_found", "No such document.")
    chunks = session.scalars(
        select(DocumentChunk.content)
        .where(DocumentChunk.document_id == document.id)
        .order_by(DocumentChunk.position)
    )
    content = "\n\n".join(c.removeprefix(document.title).lstrip() for c in chunks)
    return DocumentDetail(**_document_out(document).model_dump(), content=content)


@router.post("/documents", status_code=201)
def upload_document(
    body: UploadBody,
    response: Response,
    session: SessionDep,
    current: CurrentUserDep,
    embedder: Annotated[Embedder, Depends(get_embedder)],
) -> UploadOut:
    """Add a document, or re-ingest a new version of one with the same file name."""
    if not any(scope_for(current.roles, p) for p in MANAGE_PERMISSIONS.values()):
        _require_manage(current, "hr", "it")
    try:
        parsed = parse_document(body.content)
    except DocumentFormatError as error:
        raise ApiError(422, "invalid_document", str(error)) from None
    department = parsed.department.lower()
    if department not in MANAGE_PERMISSIONS:
        raise ApiError(422, "invalid_document", "department must be hr or it.")
    _require_manage(current, department, parsed.visibility)
    existing = session.scalar(
        select(Document).where(Document.source_path.endswith(f"/{body.filename}", autoescape=True))
    )
    if existing:
        _require_manage(current, existing.department.lower(), existing.visibility)
    source_path = existing.source_path if existing else f"uploads/{body.filename}"
    try:
        result, chunks = ingest_document(session, embedder, source_path, body.content)
    except ProviderError:
        raise ApiError(
            503, "model_unavailable", "The AI service is unavailable. Try again shortly."
        ) from None
    document = session.scalar(select(Document).where(Document.source_path == source_path))
    audit.record(
        action="document.upload",
        outcome=audit.SUCCESS,
        target_type="document",
        target_id=str(document.id),
        actor_id=current.user.id,
        details={"result": result, "version": document.version},
    )
    if result != "added":
        response.status_code = 200
    return UploadOut(**_document_out(document).model_dump(), result=result, chunks_written=chunks)
