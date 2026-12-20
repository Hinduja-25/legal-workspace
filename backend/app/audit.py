"""Write activity-log rows. Kept free of router imports so any module can use it.

`log_activity` only adds a row to the caller's transaction, so the log entry commits
or rolls back together with the change it describes. Never put document text,
passwords, tokens or keys into `details`.
"""

import uuid

from sqlalchemy.orm import Session

from app.models import ActivityLog


def log_activity(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    matter_id: int | None = None,
    document_id: int | None = None,
    branch_id: uuid.UUID | None = None,
    revision_id: uuid.UUID | None = None,
    details: dict | None = None,
) -> None:
    db.add(ActivityLog(
        actor_id=actor_id, action=action, matter_id=matter_id, document_id=document_id,
        branch_id=branch_id, revision_id=revision_id, details=details or {},
    ))
