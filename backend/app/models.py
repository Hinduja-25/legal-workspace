from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    LargeBinary,
    DateTime,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

from datetime import datetime

class Firm(Base):
    __tablename__ = "firms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("firm_id", "id", name="uq_users_firm_id_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("firm_id", "id", name="uq_clients_firm_id_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    name: Mapped[str] = mapped_column(String(200))


class Matter(Base):
    __tablename__ = "matters"
    __table_args__ = (
        UniqueConstraint("firm_id", "id", name="uq_matters_firm_id_id"),
        UniqueConstraint("firm_id", "code", name="uq_matters_firm_code"),
        ForeignKeyConstraint(
            ["firm_id", "client_id"],
            ["clients.firm_id", "clients.id"],
            name="fk_matters_client_same_firm",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int]
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))


class MatterMembership(Base):
    __tablename__ = "matter_memberships"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "user_id"],
            ["users.firm_id", "users.id"],
            name="fk_memberships_user_same_firm",
        ),
        ForeignKeyConstraint(
            ["firm_id", "matter_id"],
            ["matters.firm_id", "matters.id"],
            name="fk_memberships_matter_same_firm",
        ),
        CheckConstraint(
            "role IN ('partner', 'editor', 'invited_reviewer')",
            name="ck_memberships_role",
        ),
    )

    firm_id: Mapped[int]
    matter_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(24))


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("matter_id", "source_key", name="uq_documents_matter_source"),
        ForeignKeyConstraint(
            ["matter_id", "folder_id"], ["folders.matter_id", "folders.id"],
            name="fk_documents_folder_same_matter",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    matter_id: Mapped[int] = mapped_column(ForeignKey("matters.id"))
    source_key: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(255))
    folder_id: Mapped[int | None]


class SourceRevision(Base):
    __tablename__ = "source_revisions"
    __table_args__ = (
        UniqueConstraint("document_id", "version", name="uq_source_revisions_version"),
        ForeignKeyConstraint(
            ["document_id", "replaces_version"],
            ["source_revisions.document_id", "source_revisions.version"],
            name="fk_source_revisions_replaces",
        ),
        CheckConstraint("version > 0", name="ck_source_revisions_positive_version"),
        CheckConstraint(
            "replaces_version IS NULL OR replaces_version < version",
            name="ck_source_revisions_replaces_earlier",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    version: Mapped[int]
    replaces_version: Mapped[int | None]
    original_filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(120))
    sha256: Mapped[str] = mapped_column(String(64))
    byte_size: Mapped[int]
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CaseInvitation(Base):
    __tablename__ = "case_invitations"
    __table_args__ = (
        CheckConstraint(
            "role IN ('partner', 'editor', 'invited_reviewer')",
            name="ck_case_invitations_role",
        ),
    )

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    matter_id: Mapped[int] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(24))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Folder(Base):
    __tablename__ = "folders"
    __table_args__ = (
        UniqueConstraint("matter_id", "id", name="uq_folders_matter_id"),
        ForeignKeyConstraint(
            ["matter_id", "parent_id"], ["folders.matter_id", "folders.id"],
            name="fk_folders_parent_same_matter",
        ),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_folders_not_self"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    matter_id: Mapped[int] = mapped_column(ForeignKey("matters.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    parent_id: Mapped[int | None]

class EditorDraft(Base):
    __tablename__ = "editor_drafts"
    __table_args__ = (
        CheckConstraint("revision > 0", name="ck_editor_drafts_positive_revision"),
    )

    source_id: Mapped[int] = mapped_column(ForeignKey("source_revisions.id"), primary_key=True)
    revision: Mapped[int]
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
