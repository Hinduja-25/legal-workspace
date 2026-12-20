from enum import StrEnum

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models import Document, Matter, MatterMembership, User


class Permission(StrEnum):
    VIEW_CASE = "view_case"
    READ_DOCUMENTS = "read_documents"
    COMMENT = "comment"
    REQUEST_CHANGES = "request_changes"
    EDIT_DOCUMENTS = "edit_documents"
    CREATE_BRANCH = "create_branch"
    REQUEST_REVIEW = "request_review"
    APPROVE = "approve"
    MERGE = "merge"
    MANAGE_TEAM = "manage_team"
    CORRECT_FINDINGS = "correct_findings"


REVIEWER_PERMISSIONS = {
    Permission.VIEW_CASE,
    Permission.READ_DOCUMENTS,
    Permission.COMMENT,
    Permission.REQUEST_CHANGES,
}
EDITOR_PERMISSIONS = REVIEWER_PERMISSIONS | {
    Permission.EDIT_DOCUMENTS,
    Permission.CREATE_BRANCH,
    Permission.REQUEST_REVIEW,
    Permission.CORRECT_FINDINGS,
}
ROLE_PERMISSIONS = {
    "invited_reviewer": REVIEWER_PERMISSIONS,
    "editor": EDITOR_PERMISSIONS,
    "partner": EDITOR_PERMISSIONS | {
        Permission.APPROVE,
        Permission.MERGE,
        Permission.MANAGE_TEAM,
    },
}


def not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail="Resource not found",
        headers={"Cache-Control": "private, no-store"},
    )


def require_firm_access(user: User, firm_id: int) -> None:
    if user.firm_id != firm_id:
        raise not_found()


def require_role_permission(role: str, permission: Permission) -> None:
    if permission not in ROLE_PERMISSIONS.get(role, set()):
        raise HTTPException(
            status_code=403,
            detail="Your case role cannot perform this action",
            headers={"Cache-Control": "private, no-store"},
        )


def member_matters(user: User):
    return (
        select(Matter, MatterMembership.role)
        .join(
            MatterMembership,
            and_(
                MatterMembership.matter_id == Matter.id,
                MatterMembership.firm_id == Matter.firm_id,
            ),
        )
        .where(
            Matter.firm_id == user.firm_id,
            MatterMembership.user_id == user.id,
        )
    )


def require_matter_access(
    db: Session, user: User, matter_id: int, permission: Permission
) -> tuple[Matter, str]:
    row = db.execute(
        member_matters(user).where(Matter.id == matter_id)
    ).one_or_none()
    if row is None:
        raise not_found()
    matter, role = row
    require_role_permission(role, permission)
    return matter, role


def require_document_role(
    db: Session, user: User, document_id: int, permission: Permission
) -> tuple[Document, str]:
    """Firm + case membership + role check for one document. Returns the user's case role."""
    row = db.execute(
        member_matters(user)
        .join(Document, Document.matter_id == Matter.id)
        .add_columns(Document)
        .where(Document.id == document_id)
    ).one_or_none()
    if row is None:
        raise not_found()
    _, role, document = row
    require_role_permission(role, permission)
    return document, role


def require_document_access(
    db: Session, user: User, document_id: int, permission: Permission
) -> Document:
    return require_document_role(db, user, document_id, permission)[0]


def has_permission(role: str, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())
