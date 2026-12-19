from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select

from app.auth import DbSession, get_current_user
from app.models import Document, Folder, Matter, MatterMembership, User
from app.permissions import (
    ROLE_PERMISSIONS,
    Permission,
    member_matters,
    not_found,
    require_document_access,
    require_firm_access,
    require_matter_access,
)


def private_response(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(
    tags=["workspace"], dependencies=[Depends(private_response)]
)
SignedInUser = Annotated[User, Depends(get_current_user)]


def matter_payload(matter: Matter, role: str) -> dict:
    return {"id": matter.id, "code": matter.code, "name": matter.name, "role": role}


def document_payload(document: Document) -> dict:
    return {"id": document.id, "matter_id": document.matter_id,
            "title": document.title, "folder_id": document.folder_id}


@router.get("/firms/{firm_id}/matters")
def list_matters(firm_id: int, db: DbSession, user: SignedInUser) -> list[dict]:
    require_firm_access(user, firm_id)
    rows = db.execute(member_matters(user).order_by(Matter.code))
    return [
        matter_payload(matter, role)
        for matter, role in rows
        if Permission.VIEW_CASE in ROLE_PERMISSIONS.get(role, set())
    ]


@router.get("/matters/{matter_id}")
def get_matter(matter_id: int, db: DbSession, user: SignedInUser) -> dict:
    matter, role = require_matter_access(db, user, matter_id, Permission.VIEW_CASE)
    return matter_payload(matter, role)


@router.get("/matters/{matter_id}/documents")
def list_documents(
    matter_id: int, db: DbSession, user: SignedInUser, q: str = "",
    folder_id: int | None = None, root_only: bool = False
) -> list[dict]:
    matter, _ = require_matter_access(db, user, matter_id, Permission.READ_DOCUMENTS)
    query = select(Document).where(Document.matter_id == matter.id)
    if folder_id is not None:
        if db.scalar(select(Folder.id).where(Folder.id == folder_id, Folder.matter_id == matter.id)) is None:
            raise not_found()
        query = query.where(Document.folder_id == folder_id)
    elif root_only:
        query = query.where(Document.folder_id.is_(None))
    if q.strip():
        query = query.where(Document.title.icontains(q.strip(), autoescape=True))
    return [
        document_payload(document)
        for document in db.scalars(query.order_by(Document.title, Document.id))
    ]


@router.get("/documents/{document_id}")
def get_document(document_id: int, db: DbSession, user: SignedInUser) -> dict:
    document = require_document_access(
        db, user, document_id, Permission.READ_DOCUMENTS
    )
    return document_payload(document)

@router.get("/matters/{matter_id}/team")
def list_team(matter_id: int, db: DbSession, user: SignedInUser) -> list[dict]:
    matter, _ = require_matter_access(db, user, matter_id, Permission.VIEW_CASE)

    rows = db.execute(
        select(User.id, User.name, MatterMembership.role)
        .join(MatterMembership, MatterMembership.user_id == User.id)
        .where(
            MatterMembership.matter_id == matter.id,
            MatterMembership.firm_id == matter.firm_id,
        )
        .order_by(User.name, User.id)
    )

    return [
        {"id": member_id, "name": name, "role": role}
        for member_id, name, role in rows
    ]
