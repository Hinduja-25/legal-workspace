"""Draft editing API: branches, immutable revisions, autosave, export and source import."""

import uuid
from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_activity
from app.auth import DbSession, require_origin
from app.blocks import carry_block_ids
from app.docx_editor import export_docx, import_docx
from app.models import Branch, Document, Revision, RevisionParent, SourceRevision, User
from app.permissions import Permission, has_permission, not_found, require_document_role
from app.revisions import create_main_branch, lock_document_for_write, read_content, save_revision
from app.storage import DOCX_MEDIA_TYPE, SourceUnavailable, decrypt_source
from app.workspace import SignedInUser, private_response

router = APIRouter(tags=["editor"], dependencies=[Depends(private_response)])


def branch_payload(db: Session, branch: Branch) -> dict:
    head = db.get(Revision, branch.head_revision_id) if branch.head_revision_id else None
    return {
        "id": str(branch.id), "name": branch.name, "document_id": branch.document_id,
        "head_revision_id": str(head.id) if head else None,
        "head_number": head.number if head else None, "created_at": branch.created_at,
    }


def revision_payload(db: Session, revision: Revision) -> dict:
    author = db.get(User, revision.author_id) if revision.author_id else None
    parents = db.scalars(
        select(RevisionParent.parent_id).where(RevisionParent.revision_id == revision.id)
        .order_by(RevisionParent.position)
    )
    source = db.get(SourceRevision, revision.source_revision_id) if revision.source_revision_id else None
    return {
        "id": str(revision.id), "number": revision.number, "kind": revision.kind,
        "branch_id": str(revision.branch_id), "author": author.name if author else "System import",
        "change_note": revision.change_note, "created_at": revision.created_at,
        "parent_ids": [str(parent) for parent in parents], "content_hash": revision.content_hash,
        "source_version": source.version if source else None,
    }


def readable_branch(db: Session, actor: User, branch_id: uuid.UUID) -> tuple[Branch, Document, str]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise not_found()
    document, role = require_document_role(db, actor, branch.document_id, Permission.READ_DOCUMENTS)
    return branch, document, role


def readable_revision(db: Session, actor: User, revision_id: uuid.UUID) -> tuple[Revision, Document, str]:
    revision = db.get(Revision, revision_id)
    if revision is None:
        raise not_found()
    document, role = require_document_role(db, actor, revision.document_id, Permission.READ_DOCUMENTS)
    return revision, document, role


@router.get("/documents/{document_id}/branches")
def list_branches(document_id: int, db: DbSession, actor: SignedInUser) -> list[dict]:
    require_document_role(db, actor, document_id, Permission.READ_DOCUMENTS)
    branches = db.scalars(select(Branch).where(Branch.document_id == document_id).order_by(Branch.created_at))
    return [branch_payload(db, branch) for branch in branches]


@router.post("/documents/{document_id}/draft", dependencies=[Depends(require_origin)])
def open_draft(document_id: int, db: DbSession, actor: SignedInUser) -> dict:
    """Return the document's main draft, creating it from the latest Word original if needed."""
    document, _ = require_document_role(db, actor, document_id, Permission.READ_DOCUMENTS)
    branch = db.scalar(select(Branch).where(Branch.document_id == document.id, Branch.name == "main"))
    if branch is None:
        document, _ = lock_document_for_write(db, actor, document_id, Permission.EDIT_DOCUMENTS)
        try:
            branch = create_main_branch(db, document, actor.id)
        except ValueError as exc:
            raise HTTPException(422, f"This file can be previewed but not opened in the editor: {exc}") from None
        if branch is None:
            raise HTTPException(415, "Only Word (DOCX) documents can be opened in the editor.")
        db.commit()
    return branch_payload(db, branch)


@router.get("/branches/{branch_id}")
def get_branch(branch_id: uuid.UUID, db: DbSession, actor: SignedInUser) -> dict:
    branch, document, role = readable_branch(db, actor, branch_id)
    head = db.get(Revision, branch.head_revision_id)
    return {
        "branch": branch_payload(db, branch),
        "document": {"id": document.id, "title": document.title, "matter_id": document.matter_id},
        "role": role,
        "can_edit": has_permission(role, Permission.EDIT_DOCUMENTS),
        "can_comment": has_permission(role, Permission.COMMENT),
        "can_correct": has_permission(role, Permission.CORRECT_FINDINGS),
        "head": revision_payload(db, head),
        "content": read_content(head),
    }


@router.get("/branches/{branch_id}/revisions")
def list_revisions(branch_id: uuid.UUID, db: DbSession, actor: SignedInUser) -> list[dict]:
    branch, _, _ = readable_branch(db, actor, branch_id)
    revisions = db.scalars(
        select(Revision).where(Revision.branch_id == branch.id).order_by(Revision.number.desc())
    )
    return [revision_payload(db, revision) for revision in revisions]


@router.get("/revisions/{revision_id}")
def get_revision(revision_id: uuid.UUID, db: DbSession, actor: SignedInUser) -> dict:
    revision, _, _ = readable_revision(db, actor, revision_id)
    return {"revision": revision_payload(db, revision), "content": read_content(revision)}


class SaveRevisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: uuid.UUID
    base_revision_id: uuid.UUID | None
    content: dict
    change_note: str = Field(default="", max_length=500)


@router.put("/branches/{branch_id}/revisions", dependencies=[Depends(require_origin)])
def save_branch_revision(branch_id: uuid.UUID, body: SaveRevisionBody, db: DbSession, actor: SignedInUser) -> dict:
    revision, created = save_revision(
        db, actor, branch_id, operation_id=body.operation_id, base_revision_id=body.base_revision_id,
        content=body.content, note=body.change_note.strip(),
    )
    return {"revision": revision_payload(db, revision), "created": created}


class ImportSourceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: uuid.UUID
    base_revision_id: uuid.UUID
    source_version: int = Field(gt=0)


@router.post("/branches/{branch_id}/import-source", dependencies=[Depends(require_origin)])
def import_source_into_branch(
    branch_id: uuid.UUID, body: ImportSourceBody, db: DbSession, actor: SignedInUser,
) -> dict:
    """Replace the draft text with a (newer) Word original as a new revision.

    Paragraph IDs are carried over from the current head where the text or clause still
    matches, so the comments panel can show which comments remain valid. The original
    file itself is never modified."""
    branch, document, _ = readable_branch(db, actor, branch_id)
    source = db.scalar(select(SourceRevision).where(
        SourceRevision.document_id == document.id, SourceRevision.version == body.source_version))
    if source is None:
        raise not_found()
    if source.media_type != DOCX_MEDIA_TYPE:
        raise HTTPException(415, "Choose a Word (DOCX) source version.")
    head = db.get(Revision, branch.head_revision_id)
    try:
        imported = import_docx(decrypt_source(source))
    except SourceUnavailable:
        raise HTTPException(503, "Source unavailable") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    content = carry_block_ids(read_content(head), imported)
    revision, created = save_revision(
        db, actor, branch.id, operation_id=body.operation_id, base_revision_id=body.base_revision_id,
        content=content, kind="source_import", source_revision_id=source.id,
        note=f"Imported {source.original_filename} (source v{source.version})",
    )
    return {"revision": revision_payload(db, revision), "created": created}


@router.get("/revisions/{revision_id}/export")
def export_revision(revision_id: uuid.UUID, db: DbSession, actor: SignedInUser) -> Response:
    """Export exactly this saved revision as a Word file."""
    revision, document, _ = readable_revision(db, actor, revision_id)
    data = export_docx(read_content(revision))
    branch = db.get(Branch, revision.branch_id)
    filename = f"{PurePosixPath(document.title).stem}-{branch.name}-r{revision.number}.docx"
    log_activity(db, actor_id=actor.id, action="revision.exported", matter_id=document.matter_id,
                 document_id=document.id, branch_id=branch.id, revision_id=revision.id,
                 details={"number": revision.number})
    db.commit()
    return Response(data, media_type=DOCX_MEDIA_TYPE, headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
    })
