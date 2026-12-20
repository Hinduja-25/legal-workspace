"""The one place where draft content changes.

Autosave, importing a source version into a draft, and (in later phases) restores,
merges and accepted AI suggestions all go through `save_revision`, so every change gets
the same checks: current case permission, optimistic version check, idempotent retry
and an immutable saved revision.
"""

import uuid
from hashlib import sha256

from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import log_activity
from app.docx_editor import import_docx, validate_content
from app.models import Branch, Document, EditOperation, Matter, Revision, RevisionParent, SourceRevision, User
from app.permissions import Permission, not_found, require_document_role
from app.storage import (
    DOCX_MEDIA_TYPE,
    SourceUnavailable,
    canonical_json,
    content_hash,
    decrypt_json,
    decrypt_source,
    encrypt_json,
)


def read_content(revision: Revision) -> dict:
    """Decrypt a saved revision and check it still matches its recorded hash."""
    try:
        content = decrypt_json(revision.content_ciphertext)
    except (InvalidToken, ValueError):
        raise HTTPException(503, "Saved revision unavailable") from None
    if content_hash(content) != revision.content_hash:
        raise HTTPException(503, "Saved revision unavailable")
    return content


def lock_document_for_write(
    db: Session, actor: User, document_id: int, permission: Permission
) -> tuple[Document, str]:
    """Check access, then lock, then check access again.

    The case row is share-locked, so a concurrent role change or removal (which takes an
    exclusive lock on the same row in team.py) either finishes before this check or waits
    until this save commits. The document row lock serialises saves to one document, which
    keeps revision numbers and branch heads consistent.
    """
    document, _ = require_document_role(db, actor, document_id, permission)
    db.execute(select(Matter.id).where(Matter.id == document.matter_id).with_for_update(read=True))
    db.execute(select(Document.id).where(Document.id == document_id).with_for_update())
    return require_document_role(db, actor, document_id, permission)


def next_revision_number(db: Session, document_id: int) -> int:
    return db.scalar(
        select(func.coalesce(func.max(Revision.number), 0)).where(Revision.document_id == document_id)
    ) + 1


def add_revision(
    db: Session, *, document: Document, branch: Branch, content: dict, kind: str,
    author_id: int | None, note: str, parents: list[uuid.UUID],
    source_revision_id: int | None = None,
) -> Revision:
    """Insert a new immutable revision and move the branch head to it. Caller commits."""
    revision = Revision(
        id=uuid.uuid4(), document_id=document.id, branch_id=branch.id,
        number=next_revision_number(db, document.id), kind=kind, author_id=author_id,
        change_note=note[:500], content_ciphertext=encrypt_json(content),
        content_hash=content_hash(content), source_revision_id=source_revision_id,
    )
    db.add(revision)
    db.flush()
    for position, parent_id in enumerate(parents):
        db.add(RevisionParent(revision_id=revision.id, parent_id=parent_id, position=position))
    branch.head_revision_id = revision.id
    db.flush()
    return revision


def latest_source(db: Session, document_id: int) -> SourceRevision | None:
    return db.scalar(
        select(SourceRevision).where(SourceRevision.document_id == document_id)
        .order_by(SourceRevision.version.desc()).limit(1)
    )


def create_main_branch(db: Session, document: Document, author_id: int | None) -> Branch | None:
    """Create the `main` draft of a Word document from its latest original. Caller commits.

    Returns None for PDFs. Raises ValueError when the Word file uses content the editor
    cannot represent (for example tables or nested lists).
    """
    existing = db.scalar(select(Branch).where(Branch.document_id == document.id, Branch.name == "main"))
    if existing is not None:
        return existing
    source = latest_source(db, document.id)
    if source is None or source.media_type != DOCX_MEDIA_TYPE:
        return None
    try:
        content = import_docx(decrypt_source(source))
    except SourceUnavailable:
        raise ValueError("The original file could not be read.") from None
    branch = Branch(document_id=document.id, name="main", created_by=author_id)
    db.add(branch)
    db.flush()
    revision = add_revision(
        db, document=document, branch=branch, content=content, kind="import", author_id=author_id,
        note=f"Imported {source.original_filename} (source v{source.version})", parents=[],
        source_revision_id=source.id,
    )
    log_activity(db, actor_id=author_id, action="branch.created", matter_id=document.matter_id,
                 document_id=document.id, branch_id=branch.id, revision_id=revision.id,
                 details={"branch": "main", "number": revision.number, "source_version": source.version})
    return branch


def save_revision(
    db: Session, actor: User, branch_id: uuid.UUID, *, operation_id: uuid.UUID,
    base_revision_id: uuid.UUID | None, content: dict, kind: str = "edit", note: str = "",
    source_revision_id: int | None = None,
) -> tuple[Revision, bool]:
    """Save `content` as the next revision of a branch. Returns (revision, created).

    1. Check the user's *current* case access and edit permission (after locking).
    2. A retried request (same operation_id, same user, same payload) returns the revision
       it created the first time, so a lost "Saved" reply cannot create a duplicate.
       Reusing an operation_id for different content is rejected.
    3. If the branch moved on since the client's base revision, reject with 409 and the
       current head. Nothing is overwritten. (Phase 3 adds block-level reconciliation.)
    4. Content identical to the head is acknowledged without a new revision.
    5. Otherwise insert the revision, its parent link, the new head, the operation record
       and the activity entry in one transaction.
    """
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise not_found()
    document, _ = lock_document_for_write(db, actor, branch.document_id, Permission.EDIT_DOCUMENTS)
    db.refresh(branch)

    payload_hash = sha256(canonical_json({
        "branch": str(branch.id), "base": str(base_revision_id) if base_revision_id else None,
        "kind": kind, "note": note, "source": source_revision_id, "content": content,
    })).hexdigest()
    previous = db.get(EditOperation, operation_id)
    if previous is not None:
        if previous.user_id != actor.id or previous.payload_hash != payload_hash:
            raise HTTPException(409, {"code": "operation_reused",
                                      "message": "This save ID was already used for different content."})
        return db.get(Revision, previous.result_revision_id), False

    head = db.get(Revision, branch.head_revision_id) if branch.head_revision_id else None
    if base_revision_id != branch.head_revision_id:
        raise HTTPException(409, {
            "code": "stale_base",
            "message": "Someone saved a newer version of this draft. Your changes have not been saved.",
            "head_revision_id": str(head.id) if head else None,
            "head_number": head.number if head else None,
        })
    try:
        validate_content(content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None

    created = head is None or head.content_hash != content_hash(content)
    if created:
        revision = add_revision(
            db, document=document, branch=branch, content=content, kind=kind, author_id=actor.id,
            note=note or {"edit": "Autosave"}.get(kind, ""), parents=[head.id] if head else [],
            source_revision_id=source_revision_id,
        )
        log_activity(db, actor_id=actor.id, action=f"revision.{kind}", matter_id=document.matter_id,
                     document_id=document.id, branch_id=branch.id, revision_id=revision.id,
                     details={"number": revision.number})
    else:
        revision = head
    db.add(EditOperation(
        operation_id=operation_id, user_id=actor.id, branch_id=branch.id,
        base_revision_id=base_revision_id, payload_hash=payload_hash, result_revision_id=revision.id,
    ))
    db.commit()
    return revision, created
