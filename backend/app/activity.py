"""Recent activity for a case (the case members' view of the activity log)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.auth import DbSession, get_current_user
from app.models import ActivityLog, User
from app.permissions import Permission, require_matter_access
from app.workspace import private_response

router = APIRouter(tags=["activity"], dependencies=[Depends(private_response)])


@router.get("/matters/{matter_id}/activity")
def list_activity(
    matter_id: int, db: DbSession, user: Annotated[User, Depends(get_current_user)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict]:
    require_matter_access(db, user, matter_id, Permission.VIEW_CASE)
    rows = db.execute(
        select(ActivityLog, User.name)
        .outerjoin(User, User.id == ActivityLog.actor_id)
        .where(ActivityLog.matter_id == matter_id)
        .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
        .limit(limit)
    )
    return [
        {
            "id": entry.id, "action": entry.action, "actor": name or "System",
            "document_id": entry.document_id,
            "branch_id": str(entry.branch_id) if entry.branch_id else None,
            "revision_id": str(entry.revision_id) if entry.revision_id else None,
            "details": entry.details, "created_at": entry.created_at,
        }
        for entry, name in rows
    ]
