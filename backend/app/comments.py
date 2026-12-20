"""Comments on draft paragraphs and passages, and where each one currently points.

A comment stores its document, branch, the revision it was written on, the paragraph's
stable block ID and (for a passage) the quoted text and offsets. Its location in any
later revision is worked out from the block ID, never from position alone, so a moved
paragraph keeps its comments and a deleted one leaves them visibly unresolved instead
of re-attaching them to unrelated text.
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.audit import log_activity
from app.auth import DbSession, require_origin
from app.blocks import Block, iter_blocks
from app.models import Branch, Comment, Revision, User
from app.permissions import Permission, not_found, require_document_role
from app.revisions import read_content
from app.workspace import SignedInUser, private_response

router = APIRouter(tags=["comments"], dependencies=[Depends(private_response)])

STATUS_LABELS = {
    "attached": "Attached",
    "moved": "Attached — paragraph moved",
    "text_changed": "Text changed — needs review",
    "unresolved": "Location unresolved — paragraph deleted",
}
MIN_HINT_QUOTE = 20


def anchor_status(comment: Comment, blocks: list[Block]) -> dict:
    """Where does this comment point in the given revision's blocks?"""
    position = next((index for index, block in enumerate(blocks) if block.id == comment.block_id), None)
    if position is None:
        hint = None
        if comment.quote and len(comment.quote) >= MIN_HINT_QUOTE:
            matches = [block for block in blocks if comment.quote in block.text]
            if len(matches) == 1:
                # Shown as a suggestion only. The comment is never silently re-attached.
                hint = {"block_id": matches[0].id, "text": "The quoted text appears once elsewhere in this draft."}
        return {"status": "unresolved", "block_index": None, "hint": hint}
    block = blocks[position]
    if comment.quote and comment.quote not in block.text:
        status = "text_changed"
    elif position != comment.anchor_index:
        status = "moved"
    else:
        status = "attached"
    return {"status": status, "block_index": position, "hint": None}


def comment_payload(db, comment: Comment, blocks: list[Block]) -> dict:
    names = {user.id: user.name for user in db.scalars(
        select(User).where(User.id.in_({comment.author_id, comment.resolved_by} - {None})))}
    revision = db.get(Revision, comment.revision_id)
    anchor = anchor_status(comment, blocks)
    return {
        "id": str(comment.id), "document_id": comment.document_id, "branch_id": str(comment.branch_id),
        "revision_id": str(comment.revision_id), "revision_number": revision.number,
        "block_id": comment.block_id, "quote": comment.quote,
        "start_offset": comment.start_offset, "end_offset": comment.end_offset,
        "body": comment.body, "status": comment.status,
        "author": names.get(comment.author_id), "created_at": comment.created_at,
        "resolved_by": names.get(comment.resolved_by), "resolved_at": comment.resolved_at,
        "anchor": {**anchor, "label": STATUS_LABELS[anchor["status"]]},
    }


def branch_for(db, actor: User, branch_id: uuid.UUID, permission: Permission) -> tuple[Branch, int]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise not_found()
    document, _ = require_document_role(db, actor, branch.document_id, permission)
    return branch, document.matter_id


def revision_blocks(db, branch: Branch, revision_id: uuid.UUID | None) -> tuple[Revision, list[Block]]:
    revision = db.get(Revision, revision_id or branch.head_revision_id)
    if revision is None or revision.document_id != branch.document_id:
        raise not_found()
    return revision, iter_blocks(read_content(revision))


@router.get("/branches/{branch_id}/comments")
def list_comments(branch_id: uuid.UUID, db: DbSession, actor: SignedInUser,
                  revision_id: uuid.UUID | None = None) -> dict:
    """Comments on this branch, with each location checked against `revision_id`
    (default: the branch head)."""
    branch, _ = branch_for(db, actor, branch_id, Permission.READ_DOCUMENTS)
    revision, blocks = revision_blocks(db, branch, revision_id)
    comments = db.scalars(select(Comment).where(Comment.branch_id == branch.id).order_by(Comment.created_at))
    return {"revision_id": str(revision.id), "revision_number": revision.number,
            "comments": [comment_payload(db, comment, blocks) for comment in comments]}


class CommentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: uuid.UUID
    block_id: str = Field(min_length=36, max_length=36)
    quote: str | None = Field(default=None, min_length=1, max_length=2000)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    body: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def offsets_need_quote(self):
        if (self.start_offset is None) != (self.end_offset is None):
            raise ValueError("Send both offsets or neither.")
        if self.start_offset is not None and (self.quote is None or self.end_offset <= self.start_offset):
            raise ValueError("A passage comment needs the quoted text and a valid range.")
        return self


@router.post("/branches/{branch_id}/comments", status_code=201, dependencies=[Depends(require_origin)])
def create_comment(branch_id: uuid.UUID, body: CommentCreate, db: DbSession, actor: SignedInUser) -> dict:
    branch, matter_id = branch_for(db, actor, branch_id, Permission.COMMENT)
    revision, blocks = revision_blocks(db, branch, body.revision_id)
    if revision.branch_id != branch.id:
        raise HTTPException(409, "Comment on a revision saved on this branch.")
    position = next((index for index, block in enumerate(blocks) if block.id == body.block_id), None)
    if position is None:
        raise HTTPException(409, "That paragraph is not in the saved revision. Wait for the draft to save and try again.")
    if body.quote is not None and body.quote not in blocks[position].text:
        raise HTTPException(409, "The selected text is not in the saved revision. Wait for the draft to save and try again.")
    comment = Comment(
        id=uuid.uuid4(), matter_id=matter_id, document_id=branch.document_id, branch_id=branch.id,
        revision_id=revision.id, block_id=body.block_id, anchor_index=position, quote=body.quote,
        start_offset=body.start_offset, end_offset=body.end_offset, body=body.body.strip(),
        status="open", author_id=actor.id,
    )
    db.add(comment)
    log_activity(db, actor_id=actor.id, action="comment.created", matter_id=matter_id,
                 document_id=branch.document_id, branch_id=branch.id, revision_id=revision.id,
                 details={"comment_id": str(comment.id)})
    db.commit()
    return comment_payload(db, comment, blocks)


def change_status(comment_id: uuid.UUID, status: str, db, actor: User) -> dict:
    comment = db.get(Comment, comment_id)
    if comment is None:
        raise not_found()
    branch, matter_id = branch_for(db, actor, comment.branch_id, Permission.COMMENT)
    if comment.status != status:
        comment.status = status
        comment.resolved_by = actor.id if status == "resolved" else None
        comment.resolved_at = datetime.now(timezone.utc) if status == "resolved" else None
        log_activity(db, actor_id=actor.id, action=f"comment.{'resolved' if status == 'resolved' else 'reopened'}",
                     matter_id=matter_id, document_id=comment.document_id, branch_id=branch.id,
                     details={"comment_id": str(comment.id)})
        db.commit()
    _, blocks = revision_blocks(db, branch, None)
    return comment_payload(db, comment, blocks)


@router.post("/comments/{comment_id}/resolve", dependencies=[Depends(require_origin)])
def resolve_comment(comment_id: uuid.UUID, db: DbSession, actor: SignedInUser) -> dict:
    return change_status(comment_id, "resolved", db, actor)


@router.post("/comments/{comment_id}/reopen", dependencies=[Depends(require_origin)])
def reopen_comment(comment_id: uuid.UUID, db: DbSession, actor: SignedInUser) -> dict:
    return change_status(comment_id, "open", db, actor)
