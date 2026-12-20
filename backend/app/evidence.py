"""Source passages, the review table (effective date, liability cap, notice period)
and lawyer corrections.

Passages and findings are derived on request from the encrypted, never-modified original
of one specific source version. Nothing extracted is stored in plain text, and a finding
can never drift to a different version: it is always computed from, and links to, the
version it names. Extraction is deterministic sentence rules, not a model.
"""

import calendar
import re
import threading
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from io import BytesIO
from typing import Annotated, Literal

from docx import Document as WordDocument
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from sqlalchemy import select

from app.audit import log_activity
from app.auth import DbSession, require_origin
from app.models import Document, FindingCorrection, SourceRevision, User
from app.permissions import Permission, not_found, require_document_access, require_matter_access
from app.storage import DOCX_MEDIA_TYPE, SourceUnavailable, decrypt_source
from app.workspace import SignedInUser, private_response

router = APIRouter(tags=["evidence"], dependencies=[Depends(private_response)])
EXTRACTOR_VERSION = "rules-1"


# ---------------------------------------------------------------- passages

@dataclass
class Passage:
    ordinal: int
    page: int | None
    kind: str  # heading | paragraph | list_item
    heading: str | None
    text: str


SENTENCE_END = (".", "!", "?", ":", "।")


def docx_passages(data: bytes) -> list[Passage]:
    word = WordDocument(BytesIO(data))
    passages: list[Passage] = []
    heading = None
    for paragraph in word.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style is not None else ""
        numbered = paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None
        if style == "Title" or style.startswith("Heading"):
            heading = text
            passages.append(Passage(len(passages), None, "heading", None, text))
        else:
            kind = "list_item" if numbered or style.startswith("List") else "paragraph"
            passages.append(Passage(len(passages), None, kind, heading, text))
    for table in word.tables:
        for row in table.rows:
            text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if text:
                passages.append(Passage(len(passages), None, "paragraph", heading, text))
    return passages


def pdf_passages(data: bytes) -> list[Passage]:
    """Rebuild headings and paragraphs from a PDF's text lines.

    A line continues the open paragraph until that paragraph ends a sentence. Otherwise a
    short line without closing punctuation is a heading, and anything else starts a new
    paragraph. Good enough for simple text PDFs; scanned PDFs have no text to cite."""
    passages: list[Passage] = []
    for page_number, page in enumerate(PdfReader(BytesIO(data)).pages, start=1):
        heading = None
        current: Passage | None = None
        for raw in (page.extract_text() or "").splitlines():
            line = " ".join(raw.split())
            if not line:
                current = None
                continue
            if current is not None and not current.text.endswith(SENTENCE_END):
                current.text += " " + line
                continue
            current = None
            if len(line) <= 80 and not line.endswith(SENTENCE_END + (",", ";")):
                heading = line
                passages.append(Passage(len(passages), page_number, "heading", None, line))
                continue
            current = Passage(len(passages), page_number, "paragraph", heading, line)
            passages.append(current)
    return passages


_cache: "OrderedDict[tuple[int, str], list[Passage]]" = OrderedDict()
_cache_lock = threading.Lock()


def passages_for(source: SourceRevision) -> list[Passage]:
    """Passages of one source version. Raises SourceUnavailable if it cannot be read.

    Cached by a hash of the stored ciphertext, so a damaged or replaced stored file is
    noticed on the next request instead of being hidden by the cache."""
    key = (source.id, sha256(source.ciphertext).hexdigest())
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    data = decrypt_source(source)
    try:
        passages = docx_passages(data) if source.media_type == DOCX_MEDIA_TYPE else pdf_passages(data)
    except Exception:
        raise SourceUnavailable from None
    with _cache_lock:
        _cache[key] = passages
        while len(_cache) > 64:
            _cache.popitem(last=False)
    return passages


# ---------------------------------------------------------------- extraction rules

MONTHS = {name.lower(): number for number, name in enumerate(calendar.month_name) if name}
DATE = re.compile(r"\b(\d{1,2})\s+(" + "|".join(calendar.month_name[1:]) + r")\s+(\d{4})\b", re.IGNORECASE)
AMOUNT = re.compile(r"\bINR\s?(\d{1,3}(?:,\d{2,3})+|\d+)\b")
DAYS = re.compile(r"\b(\d{1,4})\s+(?:calendar\s+|business\s+|working\s+)?days?\b", re.IGNORECASE)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?।])\s+(?=[\"“(\dA-Z\u0900-\u097F])")
PROPOSED = re.compile(r"\bpropos", re.IGNORECASE)
UNDECIDED = re.compile(
    r"\bno notice\b|\bnot (?:yet )?(?:been )?(?:agreed|decided|confirmed)\b|\bundecided\b"
    r"|\bto be (?:agreed|confirmed|decided)\b",
    re.IGNORECASE,
)

FIELDS = {
    "effective_date": {
        "label": "Effective date",
        "keyword": re.compile(r"effective date|takes? effect|commencement date|comes? into force"
                              r"|agreement starts|start date", re.IGNORECASE),
    },
    "liability_cap": {"label": "Liability cap", "keyword": re.compile(r"liabilit", re.IGNORECASE)},
    "notice_period": {"label": "Notice period", "keyword": re.compile(r"\bnotice", re.IGNORECASE)},
}
FieldName = Literal["effective_date", "liability_cap", "notice_period"]


def sentences(text: str) -> list[tuple[int, int, str]]:
    result, start = [], 0
    for match in SENTENCE_SPLIT.finditer(text):
        result.append((start, match.start(), text[start:match.start()]))
        start = match.end()
    result.append((start, len(text), text[start:]))
    return [item for item in result if item[2].strip()]


def parse_date(match: re.Match) -> tuple[str, str]:
    day, month, year = int(match.group(1)), MONTHS[match.group(2).lower()], int(match.group(3))
    return f"{day} {calendar.month_name[month]} {year}", f"{year:04d}-{month:02d}-{day:02d}"


def parse_amount(match: re.Match) -> tuple[str, str]:
    return f"INR {match.group(1)}", match.group(1).replace(",", "")


def parse_days(match: re.Match) -> tuple[str, str]:
    days = int(match.group(1))
    return f"{days} day{'s' if days != 1 else ''}", str(days)


VALUE_PATTERNS = {
    "effective_date": (DATE, parse_date),
    "liability_cap": (AMOUNT, parse_amount),
    "notice_period": (DAYS, parse_days),
}


@dataclass
class Citation:
    ordinal: int
    page: int | None
    heading: str | None
    sentence: str
    start: int
    end: int


@dataclass
class FieldResult:
    outcome: str  # value | stated_unknown | not_found | ambiguous
    value_text: str | None = None
    normalized: str | None = None
    qualifier: str | None = None
    candidates: list[str] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)


def extract(passages: list[Passage], field_name: str) -> FieldResult:
    """Find one detail in a source.

    A sentence counts when it contains a value of the right kind (a date, an INR amount,
    a number of days) and mentions the detail, in the sentence or its heading. A notice
    sentence saying the period is not agreed/undecided is recorded as stated-unknown.
    Several different values make the result ambiguous: nothing is silently chosen.
    A missing value is `not_found`, never zero."""
    keyword = FIELDS[field_name]["keyword"]
    pattern, parse = VALUE_PATTERNS[field_name]
    values: list[tuple[str, str, Citation, bool]] = []
    ambiguous: list[Citation] = []
    undecided: list[Citation] = []
    for passage in passages:
        if passage.kind == "heading":
            continue
        for start, end, sentence in sentences(passage.text):
            mentioned = keyword.search(sentence) or (passage.heading and keyword.search(passage.heading))
            if not mentioned:
                continue
            citation = Citation(passage.ordinal, passage.page, passage.heading, sentence, start, end)
            found = {parse(match) for match in pattern.finditer(sentence)}
            if len({normalized for _, normalized in found}) > 1:
                ambiguous.append(citation)
            elif found:
                text, normalized = next(iter(found))
                proposed = bool(PROPOSED.search(sentence) or PROPOSED.search(passage.heading or ""))
                values.append((text, normalized, citation, proposed))
            elif field_name == "notice_period" and keyword.search(sentence) and UNDECIDED.search(sentence):
                undecided.append(citation)

    distinct = {normalized for _, normalized, _, _ in values}
    if len(distinct) > 1 or (values and ambiguous) or (ambiguous and not values):
        candidates = sorted({text for text, _, _, _ in values}) or []
        return FieldResult("ambiguous", candidates=candidates,
                           citations=[c for _, _, c, _ in values] + ambiguous)
    if values:
        text, normalized, _, _ = values[0]
        proposed = all(p for _, _, _, p in values)
        return FieldResult("value", text, normalized, "proposed" if proposed else None,
                           citations=[c for _, _, c, _ in values])
    if undecided:
        return FieldResult("stated_unknown", citations=undecided)
    return FieldResult("not_found")


OUTCOME_LABELS = {
    "stated_unknown": "Not agreed — the document says it is undecided",
    "not_found": "Not stated in this document",
    "ambiguous": "Several values — needs review",
}


# ---------------------------------------------------------------- API

@router.get("/documents/{document_id}/sources/{version}/passages")
def source_passages(document_id: int, version: int, db: DbSession, actor: SignedInUser) -> dict:
    require_document_access(db, actor, document_id, Permission.READ_DOCUMENTS)
    source = db.scalar(select(SourceRevision).where(
        SourceRevision.document_id == document_id, SourceRevision.version == version))
    if source is None:
        raise not_found()
    latest = db.scalar(select(SourceRevision.version).where(SourceRevision.document_id == document_id)
                       .order_by(SourceRevision.version.desc()).limit(1))
    try:
        passages = passages_for(source)
    except SourceUnavailable:
        raise HTTPException(503, "Source unavailable") from None
    return {
        "document_id": document_id, "version": version, "latest_version": latest,
        "is_latest": version == latest, "filename": source.original_filename,
        "media_type": source.media_type, "passages": [asdict(p) for p in passages],
    }


def correction_payload(correction: FindingCorrection, names: dict[int, str]) -> dict:
    return {
        "id": correction.id, "value_text": correction.value_text, "normalized": correction.normalized,
        "note": correction.note, "author": names.get(correction.author_id),
        "created_at": correction.created_at, "label": "Lawyer correction — not partner approval",
        "approved": False,
    }


def field_status(field_name: str, current: list[dict]) -> tuple[str, str]:
    readable = [entry for entry in current if entry["available"]]
    if not readable:
        return "no_sources", "No readable source selected"
    known = {entry["normalized"] for entry in readable if entry["outcome"] == "value"}
    if len(known) > 1:
        return "different", "Different values — needs review"
    if any(entry["outcome"] == "ambiguous" for entry in readable):
        return "needs_review", "A source states several values — needs review"
    if known and any(entry["outcome"] in ("stated_unknown", "not_found") for entry in readable):
        return "partial", "Not stated in every source — needs review"
    if known:
        return "consistent", "Same value in every source — not yet approved"
    suffix = " (not 0 days)" if field_name == "notice_period" else ""
    return "unknown", f"Unknown — no source states a value{suffix}"


@router.get("/matters/{matter_id}/review-table")
def review_table(
    matter_id: int, db: DbSession, actor: SignedInUser,
    document_ids: Annotated[list[int], Query()] = [],  # noqa: B006 - FastAPI query default
) -> dict:
    """Compare the three details across the chosen case documents.

    Each document contributes its current version, plus older versions labelled "Older
    version" that keep linking to their own text. Lawyer corrections are listed separately
    and never change the document values or count as approval."""
    matter, _ = require_matter_access(db, actor, matter_id, Permission.READ_DOCUMENTS)
    documents = {d.id: d for d in db.scalars(select(Document).where(Document.matter_id == matter.id))}
    wanted = list(dict.fromkeys(document_ids))
    if any(document_id not in documents for document_id in wanted):
        raise not_found()

    entries: dict[str, list[dict]] = {name: [] for name in FIELDS}
    for document_id in wanted:
        document = documents[document_id]
        versions = db.scalars(select(SourceRevision).where(SourceRevision.document_id == document_id)
                              .order_by(SourceRevision.version.desc())).all()
        for index, source in enumerate(versions):
            base = {
                "document_id": document_id, "document_title": document.title,
                "source_version": source.version, "filename": source.original_filename,
                "media_type": source.media_type, "is_current": index == 0,
                "version_label": None if index == 0 else "Older version",
            }
            try:
                passages = passages_for(source)
            except SourceUnavailable:
                passages = None
            for name in FIELDS:
                if passages is None:
                    entries[name].append({**base, "available": False, "availability_label": "Source unavailable",
                                          "outcome": "unavailable", "outcome_label": "Source unavailable",
                                          "value_text": None, "normalized": None, "qualifier": None,
                                          "candidates": [], "citations": []})
                    continue
                result = extract(passages, name)
                label = result.value_text if result.outcome == "value" else OUTCOME_LABELS[result.outcome]
                if result.qualifier:
                    label += f" ({result.qualifier})"
                entries[name].append({
                    **base, "available": True, "availability_label": None,
                    "outcome": result.outcome, "outcome_label": label, "value_text": result.value_text,
                    "normalized": result.normalized, "qualifier": result.qualifier,
                    "candidates": result.candidates, "citations": [asdict(c) for c in result.citations],
                })

    corrections = db.scalars(select(FindingCorrection).where(FindingCorrection.matter_id == matter.id)
                             .order_by(FindingCorrection.created_at.desc(), FindingCorrection.id.desc())).all()
    names = {user.id: user.name for user in db.scalars(
        select(User).where(User.id.in_({c.author_id for c in corrections})))} if corrections else {}
    fields = []
    for name, spec in FIELDS.items():
        current = [entry for entry in entries[name] if entry["is_current"]]
        status, status_label = field_status(name, current)
        history = [correction_payload(c, names) for c in corrections if c.field == name]
        fields.append({
            "field": name, "label": spec["label"], "status": status, "status_label": status_label,
            "entries": entries[name], "correction": history[0] if history else None, "corrections": history,
        })
    return {
        "extractor": EXTRACTOR_VERSION,
        "documents": [{"id": d.id, "title": d.title} for d in sorted(documents.values(), key=lambda d: d.title)],
        "selected_document_ids": wanted,
        "fields": fields,
    }


class CorrectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: FieldName
    value: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=1000)


def parse_correction(field_name: str, value: str) -> tuple[str, str]:
    value = " ".join(value.split())
    if field_name == "effective_date":
        match = DATE.fullmatch(value)
        if not match:
            raise HTTPException(422, "Enter a date like 15 June 2027.")
        return parse_date(match)
    if field_name == "liability_cap":
        match = re.fullmatch(r"(?:INR\s?)?(\d{1,3}(?:,\d{2,3})+|\d+)", value, re.IGNORECASE)
        if not match:
            raise HTTPException(422, "Enter an amount like INR 4,000,000.")
        amount = int(match.group(1).replace(",", ""))
        return f"INR {amount:,}", str(amount)
    match = re.fullmatch(r"(\d{1,4})(?:\s+(?:calendar\s+)?days?)?", value, re.IGNORECASE)
    if not match:
        raise HTTPException(422, "Enter a number of days like 30 days.")
    days = int(match.group(1))
    return f"{days} day{'s' if days != 1 else ''}", str(days)


@router.post("/matters/{matter_id}/corrections", status_code=201, dependencies=[Depends(require_origin)])
def add_correction(matter_id: int, body: CorrectionBody, db: DbSession, actor: SignedInUser) -> dict:
    matter, _ = require_matter_access(db, actor, matter_id, Permission.CORRECT_FINDINGS)
    value_text, normalized = parse_correction(body.field, body.value)
    correction = FindingCorrection(matter_id=matter.id, field=body.field, value_text=value_text,
                                   normalized=normalized, note=body.note.strip(), author_id=actor.id)
    db.add(correction)
    db.flush()
    log_activity(db, actor_id=actor.id, action="finding.corrected", matter_id=matter.id,
                 details={"field": body.field, "correction_id": correction.id})
    db.commit()
    return correction_payload(correction, {actor.id: actor.name})
