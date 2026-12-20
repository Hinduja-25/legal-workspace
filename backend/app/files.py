from hashlib import sha256
from html import escape
from io import BytesIO
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4
from zipfile import ZipFile

from docx import Document as WordDocument
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pypdf import PdfReader
from sqlalchemy import select

from app.audit import log_activity
from app.auth import DbSession, require_origin
from app.models import Document, Folder, SourceRevision
from app.permissions import Permission, not_found, require_document_access, require_matter_access
from app.revisions import create_main_branch
from app.storage import DOCX_MEDIA_TYPE, PDF_MEDIA_TYPE, SourceUnavailable, cipher, decrypt_source
from app.team import lock_matter
from app.workspace import SignedInUser, document_payload, private_response

router = APIRouter(tags=["files"], dependencies=[Depends(private_response)])
MAX_FILE_BYTES = 10 * 1024 * 1024
MEDIA_TYPES = {".pdf": PDF_MEDIA_TYPE, ".docx": DOCX_MEDIA_TYPE}


def clean_name(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 255 or value in {".", ".."} or any(
        char in '/\\' or ord(char) < 32 or ord(char) == 127 for char in value
    ):
        raise ValueError("Use a name of 1–255 characters without path separators or control characters")
    return value


class FolderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    parent_id: int | None = Field(default=None, gt=0)

    _name = field_validator("name")(clean_name)


class FolderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    parent_id: int | None = Field(default=None, gt=0)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if value is None:
            raise ValueError("Name cannot be null")
        return clean_name(value)


class DocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = None
    folder_id: int | None = Field(default=None, gt=0)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value):
        if value is None:
            raise ValueError("Title cannot be null")
        return clean_name(value)


def folder_payload(folder: Folder) -> dict:
    return {"id": folder.id, "matter_id": folder.matter_id,
            "name": folder.name, "parent_id": folder.parent_id}


def source_payload(source: SourceRevision) -> dict:
    return {"id": source.id, "document_id": source.document_id, "version": source.version,
            "replaces_version": source.replaces_version,
            "original_filename": source.original_filename, "media_type": source.media_type,
            "sha256": source.sha256, "byte_size": source.byte_size}


def editable_case(db, actor, matter_id):
    require_matter_access(db, actor, matter_id, Permission.EDIT_DOCUMENTS)
    lock_matter(db, matter_id)
    return require_matter_access(db, actor, matter_id, Permission.EDIT_DOCUMENTS)[0]


def folder_in_case(db, folder_id, matter_id):
    folder = db.scalar(select(Folder).where(
        Folder.id == folder_id, Folder.matter_id == matter_id
    ))
    if folder is None:
        raise not_found()
    return folder


def validate_upload(upload: UploadFile) -> tuple[str, str, bytes]:
    try:
        name = clean_name(upload.filename or "")
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in MEDIA_TYPES:
        raise HTTPException(415, "Upload a PDF or DOCX file")
    data = upload.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "The file exceeds the 10 MiB upload limit")
    if not data:
        raise HTTPException(422, "The file is empty")
    try:
        if suffix == ".pdf":
            if not data.startswith(b"%PDF-"):
                raise ValueError("Invalid PDF signature")
            pdf = PdfReader(BytesIO(data))
            if pdf.is_encrypted or not len(pdf.pages):
                raise ValueError("Use an unencrypted PDF with at least one page")
        else:
            with ZipFile(BytesIO(data)) as archive:
                entries = archive.infolist()
                if len(entries) > 1000 or sum(entry.file_size for entry in entries) > 50 * 1024 * 1024:
                    raise ValueError("The expanded DOCX is too large")
                if archive.testzip() is not None or "word/document.xml" not in archive.namelist():
                    raise ValueError("Invalid DOCX archive")
            WordDocument(BytesIO(data))
    except Exception:
        raise HTTPException(422, "The file is not a supported, readable PDF or DOCX") from None
    return name, MEDIA_TYPES[suffix], data


def make_source(document_id, version, previous, name, media_type, data):
    return SourceRevision(
        document_id=document_id, version=version, replaces_version=previous,
        original_filename=name, media_type=media_type, byte_size=len(data),
        sha256=sha256(data).hexdigest(), ciphertext=cipher().encrypt(data),
    )


@router.get("/matters/{matter_id}/folders")
def list_folders(matter_id: int, db: DbSession, actor: SignedInUser):
    require_matter_access(db, actor, matter_id, Permission.READ_DOCUMENTS)
    return [folder_payload(folder) for folder in db.scalars(
        select(Folder).where(Folder.matter_id == matter_id).order_by(Folder.name, Folder.id)
    )]


@router.post("/matters/{matter_id}/folders", status_code=201,
             dependencies=[Depends(require_origin)])
def create_folder(matter_id: int, body: FolderCreate, db: DbSession, actor: SignedInUser):
    editable_case(db, actor, matter_id)
    if body.parent_id is not None:
        folder_in_case(db, body.parent_id, matter_id)
    folder = Folder(matter_id=matter_id, name=body.name, parent_id=body.parent_id)
    db.add(folder)
    db.commit()
    return folder_payload(folder)


@router.patch("/folders/{folder_id}", dependencies=[Depends(require_origin)])
def update_folder(folder_id: int, body: FolderUpdate, db: DbSession, actor: SignedInUser):
    folder = db.get(Folder, folder_id)
    if folder is None:
        raise not_found()
    editable_case(db, actor, folder.matter_id)
    db.refresh(folder)
    if "parent_id" in body.model_fields_set:
        ancestor = body.parent_id
        while ancestor is not None:
            if ancestor == folder.id:
                raise HTTPException(409, "A folder cannot be moved inside itself or its descendants")
            ancestor = folder_in_case(db, ancestor, folder.matter_id).parent_id
        folder.parent_id = body.parent_id
    if "name" in body.model_fields_set:
        folder.name = body.name
    db.commit()
    return folder_payload(folder)


@router.post("/matters/{matter_id}/documents", status_code=201,
             dependencies=[Depends(require_origin)])
def upload_document(
    matter_id: int, db: DbSession, actor: SignedInUser,
    file: Annotated[UploadFile, File()],
    folder_id: Annotated[int | None, Form(gt=0)] = None,
):
    editable_case(db, actor, matter_id)
    if folder_id is not None:
        folder_in_case(db, folder_id, matter_id)
    name, media_type, data = validate_upload(file)
    document = Document(matter_id=matter_id, title=name,
                        source_key=f"UPLOAD-{uuid4()}", folder_id=folder_id)
    db.add(document)
    db.flush()
    source = make_source(document.id, 1, None, name, media_type, data)
    db.add(source)
    db.flush()
    log_activity(db, actor_id=actor.id, action="document.uploaded", matter_id=matter_id,
                 document_id=document.id, details={"source_version": 1, "media_type": media_type})
    if media_type == DOCX_MEDIA_TYPE:
        try:
            with db.begin_nested():
                create_main_branch(db, document, actor.id)
        except ValueError:
            pass  # Still previewable; opening the editor explains why it cannot be edited.
    db.commit()
    return {"document": document_payload(document), "source": source_payload(source)}


@router.patch("/documents/{document_id}", dependencies=[Depends(require_origin)])
def update_document(document_id: int, body: DocumentUpdate, db: DbSession, actor: SignedInUser):
    document = require_document_access(db, actor, document_id, Permission.EDIT_DOCUMENTS)
    editable_case(db, actor, document.matter_id)
    db.refresh(document)
    if "folder_id" in body.model_fields_set:
        if body.folder_id is not None:
            folder_in_case(db, body.folder_id, document.matter_id)
        document.folder_id = body.folder_id
    if "title" in body.model_fields_set:
        document.title = body.title
    db.commit()
    return document_payload(document)


@router.get("/documents/{document_id}/sources")
def list_sources(document_id: int, db: DbSession, actor: SignedInUser):
    require_document_access(db, actor, document_id, Permission.READ_DOCUMENTS)
    return [source_payload(source) for source in db.scalars(
        select(SourceRevision).where(SourceRevision.document_id == document_id)
        .order_by(SourceRevision.version)
    )]


@router.post("/documents/{document_id}/sources", status_code=201,
             dependencies=[Depends(require_origin)])
def upload_source(document_id: int, db: DbSession, actor: SignedInUser,
                  file: Annotated[UploadFile, File()]):
    document = require_document_access(db, actor, document_id, Permission.EDIT_DOCUMENTS)
    editable_case(db, actor, document.matter_id)
    previous = db.scalar(select(SourceRevision.version).where(
        SourceRevision.document_id == document_id
    ).order_by(SourceRevision.version.desc()).limit(1))
    name, media_type, data = validate_upload(file)
    source = make_source(document_id, (previous or 0) + 1, previous, name, media_type, data)
    db.add(source)
    log_activity(db, actor_id=actor.id, action="source.uploaded", matter_id=document.matter_id,
                 document_id=document_id,
                 details={"source_version": source.version, "replaces_version": previous})
    db.commit()
    return source_payload(source)


def read_source(db, actor, document_id, version):
    require_document_access(db, actor, document_id, Permission.READ_DOCUMENTS)
    source = db.scalar(select(SourceRevision).where(
        SourceRevision.document_id == document_id, SourceRevision.version == version
    ))
    if source is None:
        raise not_found()
    try:
        return source, decrypt_source(source)
    except SourceUnavailable:
        raise HTTPException(503, "Source unavailable") from None


def file_headers(source, disposition):
    return {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(source.original_filename, safe='')}",
        "Content-Security-Policy": "sandbox; default-src 'none'",
    }


@router.get("/documents/{document_id}/sources/{version}/download")
def download(document_id: int, version: int, db: DbSession, actor: SignedInUser):
    source, data = read_source(db, actor, document_id, version)
    return Response(data, media_type=source.media_type, headers=file_headers(source, "attachment"))


@router.get("/documents/{document_id}/sources/{version}/preview")
def preview(document_id: int, version: int, db: DbSession, actor: SignedInUser):
    source, data = read_source(db, actor, document_id, version)
    if source.media_type == MEDIA_TYPES[".pdf"]:
        return Response(data, media_type="application/pdf", headers=file_headers(source, "inline"))
    try:
        word = WordDocument(BytesIO(data))
        paragraphs = [f"<p>{escape(paragraph.text)}</p>" for paragraph in word.paragraphs]
        for table in word.tables:
            rows = [
                "<tr>" + "".join(f"<td>{escape(cell.text)}</td>" for cell in row.cells) + "</tr>"
                for row in table.rows
            ]
            paragraphs.append("<table>" + "".join(rows) + "</table>")
    except Exception:
        raise HTTPException(503, "Source unavailable") from None
    html = '<!doctype html><html><head><meta charset="utf-8"><title>Document preview</title></head><body>'
    html += f"<h1>{escape(source.original_filename)}</h1>" + "".join(paragraphs) + "</body></html>"
    headers = file_headers(source, "inline")
    headers.pop("Content-Disposition")
    return Response(html, media_type="text/html", headers=headers)
