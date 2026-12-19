from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select

from app.auth import DbSession, get_current_user
from app.models import Document, Matter, User
from app.permissions import (
    ROLE_PERMISSIONS,
    Permission,
    member_matters,
    require_document_access,
    require_firm_access,
    require_matter_access,
)


def private_response(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(
    prefix="/api", tags=["workspace"], dependencies=[Depends(private_response)]
)
SignedInUser = Annotated[User, Depends(get_current_user)]


def matter_payload(matter: Matter, role: str) -> dict:
    return {"id": matter.id, "code": matter.code, "name": matter.name, "role": role}


def document_payload(document: Document) -> dict:
    return {"id": document.id, "matter_id": document.matter_id, "title": document.title}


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
    matter_id: int, db: DbSession, user: SignedInUser, q: str = ""
) -> list[dict]:
    matter, _ = require_matter_access(db, user, matter_id, Permission.READ_DOCUMENTS)
    query = select(Document).where(Document.matter_id == matter.id)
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
