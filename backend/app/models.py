import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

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



def created_at_column():
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class ActivityLog(Base):
    """Who did what, in which case. Never stores document text or secrets."""

    __tablename__ = "activity_logs"
    __table_args__ = (Index("ix_activity_logs_matter_created", "matter_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    matter_id: Mapped[int | None] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(60))
    document_id: Mapped[int | None]
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = created_at_column()


class Branch(Base):
    """A separate working draft of one document. head_revision_id moves forward on save."""

    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("document_id", "name", name="uq_branches_document_name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    head_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("revisions.id", use_alter=True, name="fk_branches_head_revision")
    )
    base_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("revisions.id", use_alter=True, name="fk_branches_base_revision")
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at_column()


class Revision(Base):
    """An immutable saved version. A database trigger rejects UPDATE and DELETE."""

    __tablename__ = "revisions"
    __table_args__ = (
        UniqueConstraint("document_id", "number", name="uq_revisions_document_number"),
        CheckConstraint("number > 0", name="ck_revisions_positive_number"),
        CheckConstraint(
            "kind IN ('import', 'edit', 'source_import', 'restore', 'merge', 'ai')",
            name="ck_revisions_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("branches.id"), index=True)
    number: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    change_note: Mapped[str] = mapped_column(String(500), default="")
    content_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    content_hash: Mapped[str] = mapped_column(String(64))
    source_revision_id: Mapped[int | None] = mapped_column(ForeignKey("source_revisions.id"))
    created_at: Mapped[datetime] = created_at_column()


class RevisionParent(Base):
    """Links a revision to the version(s) it continues from: one parent, or two for a merge."""

    __tablename__ = "revision_parents"
    __table_args__ = (
        UniqueConstraint("revision_id", "parent_id", name="uq_revision_parents_pair"),
    )

    revision_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("revisions.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("revisions.id"), index=True)


class EditOperation(Base):
    """One client save request. A retried request with the same ID returns the stored result."""

    __tablename__ = "edit_operations"

    operation_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    branch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("branches.id"))
    base_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    payload_hash: Mapped[str] = mapped_column(String(64))
    result_revision_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("revisions.id"))
    created_at: Mapped[datetime] = created_at_column()


class Comment(Base):
    """A comment on a draft paragraph (block_id), optionally on a quoted passage inside it."""

    __tablename__ = "comments"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'resolved')", name="ck_comments_status"),
        Index("ix_comments_branch", "branch_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    matter_id: Mapped[int] = mapped_column(ForeignKey("matters.id"))
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    branch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("branches.id"))
    revision_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("revisions.id"))
    block_id: Mapped[str] = mapped_column(String(36))
    anchor_index: Mapped[int]
    quote: Mapped[str | None] = mapped_column(Text)
    start_offset: Mapped[int | None]
    end_offset: Mapped[int | None]
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="open")
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at_column()
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FindingCorrection(Base):
    """A lawyer's corrected value for a review-table detail. It is never a partner approval."""

    __tablename__ = "finding_corrections"
    __table_args__ = (
        CheckConstraint(
            "field IN ('effective_date', 'liability_cap', 'notice_period')",
            name="ck_finding_corrections_field",
        ),
        Index("ix_finding_corrections_matter_field", "matter_id", "field"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    matter_id: Mapped[int] = mapped_column(ForeignKey("matters.id"))
    field: Mapped[str] = mapped_column(String(30))
    value_text: Mapped[str] = mapped_column(String(200))
    normalized: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(String(1000), default="")
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at_column()
