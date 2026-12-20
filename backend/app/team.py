from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import log_activity
from app.auth import DbSession, hash_token, password_hasher, require_origin
from app.models import CaseInvitation, Matter, MatterMembership, User
from app.permissions import ROLE_PERMISSIONS, Permission, not_found, require_matter_access
from app.workspace import SignedInUser, private_response


router = APIRouter(
    tags=["team"],
    dependencies=[Depends(require_origin), Depends(private_response)],
)
CaseRole = Literal["partner", "editor", "invited_reviewer"]


class InviteBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: CaseRole = "invited_reviewer"


class AcceptInviteBody(BaseModel):
    token: str = Field(min_length=32, max_length=128)
    password: SecretStr
    name: str = Field(default="", max_length=200)


class ChangeRoleBody(BaseModel):
    role: CaseRole


def lock_matter(db: Session, matter_id: int) -> None:
    found = db.scalar(
        select(Matter.id).where(Matter.id == matter_id).with_for_update()
    )
    if found is None:
        raise not_found()


def managed_matter(db: Session, actor: User, matter_id: int) -> Matter:
    require_matter_access(db, actor, matter_id, Permission.MANAGE_TEAM)
    lock_matter(db, matter_id)
    matter, _ = require_matter_access(
        db, actor, matter_id, Permission.MANAGE_TEAM
    )
    return matter


def protect_last_partner(db: Session, member: MatterMembership) -> None:
    if member.role != "partner":
        return

    other_partner = db.scalar(
        select(MatterMembership.user_id)
        .where(
            MatterMembership.matter_id == member.matter_id,
            MatterMembership.role == "partner",
            MatterMembership.user_id != member.user_id,
        )
        .limit(1)
    )
    if other_partner is None:
        raise HTTPException(status_code=409, detail="This case needs a partner")


def delete_unused_invites(db: Session, matter_id: int, email: str) -> None:
    db.execute(
        delete(CaseInvitation).where(
            CaseInvitation.matter_id == matter_id,
            CaseInvitation.email == email,
            CaseInvitation.used_at.is_(None),
        )
    )


@router.post("/matters/{matter_id}/invitations", status_code=201)
def invite(matter_id: int, body: InviteBody, db: DbSession, actor: SignedInUser):
    matter = managed_matter(db, actor, matter_id)
    email = body.email.strip().lower()
    local_part, _, domain = email.partition("@")
    if not local_part or not domain or "@" in domain or any(char.isspace() for char in email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")

    current_member = db.scalar(
        select(User.id)
        .join(MatterMembership, MatterMembership.user_id == User.id)
        .where(MatterMembership.matter_id == matter_id, User.email == email)
    )
    if current_member is not None:
        raise HTTPException(status_code=409, detail="This user is already on the case")

    delete_unused_invites(db, matter_id, email)
    token = token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    db.add(
        CaseInvitation(
            token_hash=hash_token(token),
            matter_id=matter.id,
            created_by_user_id=actor.id,
            email=email,
            role=body.role,
            expires_at=expires_at,
        )
    )
    log_activity(db, actor_id=actor.id, action="invitation.created", matter_id=matter.id,
                 details={"role": body.role})
    db.commit()
    return {"token": token, "expires_at": expires_at}


def invalid_invite() -> HTTPException:
    return HTTPException(status_code=404, detail="Invitation is invalid or expired")


@router.post("/invitations/accept")
def accept_invite(body: AcceptInviteBody, db: DbSession):
    digest = hash_token(body.token)
    matter_id = db.scalar(
        select(CaseInvitation.matter_id).where(
            CaseInvitation.token_hash == digest,
            CaseInvitation.used_at.is_(None),
            CaseInvitation.expires_at > datetime.now(timezone.utc),
        )
    )
    if matter_id is None:
        raise invalid_invite()

    lock_matter(db, matter_id)
    invitation = db.scalar(
        select(CaseInvitation).where(
            CaseInvitation.token_hash == digest,
            CaseInvitation.used_at.is_(None),
            CaseInvitation.expires_at > datetime.now(timezone.utc),
        )
    )
    if invitation is None:
        raise invalid_invite()

    issuer = db.get(MatterMembership, (matter_id, invitation.created_by_user_id))
    if issuer is None or Permission.MANAGE_TEAM not in ROLE_PERMISSIONS.get(issuer.role, set()):
        raise invalid_invite()

    matter = db.get(Matter, matter_id)
    user = db.scalar(select(User).where(User.email == invitation.email))
    password = body.password.get_secret_value()

    try:
        if user is None:
            if not body.name.strip() or not password.strip():
                raise HTTPException(
                    status_code=422, detail="Enter your name and password"
                )
            user = User(
                firm_id=matter.firm_id,
                name=body.name.strip(),
                email=invitation.email,
                password_hash=password_hasher.hash(password),
            )
            db.add(user)
            db.flush()
        elif user.firm_id != matter.firm_id or not password_hasher.verify(
            password, user.password_hash
        ):
            raise HTTPException(status_code=403, detail="Cannot accept this invitation")

        if db.get(MatterMembership, (matter_id, user.id)) is not None:
            raise HTTPException(status_code=409, detail="You are already on this case")

        db.add(
            MatterMembership(
                firm_id=matter.firm_id,
                matter_id=matter_id,
                user_id=user.id,
                role=invitation.role,
            )
        )
        invitation.used_at = datetime.now(timezone.utc)
        log_activity(db, actor_id=user.id, action="invitation.accepted", matter_id=matter_id,
                     details={"role": invitation.role})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Membership changed. Try again."
        ) from None

    return {"matter_id": matter_id, "status": "accepted"}


@router.patch("/matters/{matter_id}/team/{user_id}")
def change_role(
    matter_id: int, user_id: int, body: ChangeRoleBody,
    db: DbSession, actor: SignedInUser,
):
    managed_matter(db, actor, matter_id)
    member = db.get(MatterMembership, (matter_id, user_id))
    if member is None:
        raise not_found()

    if body.role != "partner":
        protect_last_partner(db, member)
    previous_role = member.role
    member.role = body.role
    log_activity(db, actor_id=actor.id, action="member.role_changed", matter_id=matter_id,
                 details={"user_id": user_id, "from": previous_role, "to": body.role})
    db.commit()
    return {"user_id": user_id, "role": body.role}


@router.delete("/matters/{matter_id}/team/{user_id}")
def remove_member(matter_id: int, user_id: int, db: DbSession, actor: SignedInUser):
    managed_matter(db, actor, matter_id)
    member = db.get(MatterMembership, (matter_id, user_id))
    if member is None:
        raise not_found()

    protect_last_partner(db, member)
    account = db.get(User, user_id)
    delete_unused_invites(db, matter_id, account.email)
    db.delete(member)
    log_activity(db, actor_id=actor.id, action="member.removed", matter_id=matter_id,
                 details={"user_id": user_id})
    db.commit()
    return {"user_id": user_id, "status": "removed"}
