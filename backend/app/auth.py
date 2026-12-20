from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import log_activity
from app.config import settings
from app.database import SessionLocal
from app.models import AuthSession, User


router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE_NAME = "workspace_session"
COOKIE_PATH = "/"
SESSION_SECONDS = 8 * 60 * 60

password_hasher = PasswordHash.recommended()
dummy_hash = password_hasher.hash(token_urlsafe(32))


class LoginBody(BaseModel):
    email: str
    password: SecretStr


class CurrentUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    firm_id: int
    name: str
    email: str


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


DbSession = Annotated[Session, Depends(get_db)]


def require_origin(request: Request) -> None:
    if request.headers.get("origin") != settings.frontend_origin:
        raise HTTPException(status_code=403, detail="Untrusted request origin")


def hash_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def revoke_cookie_session(request: Request, db: Session) -> None:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        db.execute(
            delete(AuthSession).where(AuthSession.token_hash == hash_token(token))
        )


def get_current_user(request: Request, db: DbSession) -> User:
    token = request.cookies.get(COOKIE_NAME)
    user = None
    if token:
        user = db.scalar(
            select(User)
            .join(AuthSession, AuthSession.user_id == User.id)
            .where(
                AuthSession.token_hash == hash_token(token),
                AuthSession.expires_at > datetime.now(timezone.utc),
            )
        )
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user


@router.post("/login", response_model=CurrentUser, dependencies=[Depends(require_origin)])
def login(body: LoginBody, request: Request, response: Response, db: DbSession) -> User:
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    stored_hash = user.password_hash if user else dummy_hash
    verified = password_hasher.verify(body.password.get_secret_value(), stored_hash)
    if user is None or not verified:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    revoke_cookie_session(request, db)
    token = token_urlsafe(32)
    db.add(
        AuthSession(
            token_hash=hash_token(token),
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=SESSION_SECONDS),
        )
    )
    log_activity(db, actor_id=user.id, action="auth.login")
    db.commit()

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_SECONDS,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return user


@router.get("/me", response_model=CurrentUser)
def me(response: Response, user: Annotated[User, Depends(get_current_user)]) -> User:
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post("/logout", dependencies=[Depends(require_origin)])
def logout(request: Request, response: Response, db: DbSession) -> dict[str, str]:
    revoke_cookie_session(request, db)
    db.commit()
    response.delete_cookie(
        key=COOKIE_NAME,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ok"}