"""Immutable revisions, idempotent autosave and permission checks on every save."""

import uuid
from io import BytesIO

import pytest
from docx import Document as WordDocument
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.models import Revision
from helpers import head, replace_text, save

OLD_CAP = "INR 3,000,000"
NEW_CAP = "INR 4,000,000"


def test_every_save_creates_a_new_revision_and_keeps_the_old_one(login, ids, db):
    arjun = login("arjun")
    branch = ids.main_branch("SRC-AGREEMENT")
    first = head(arjun, branch)
    assert first["head"]["number"] == 1 and first["head"]["kind"] == "import"

    response = save(arjun, branch, first["head"]["id"], replace_text(first["content"], OLD_CAP, NEW_CAP))
    assert response.status_code == 200, response.text
    second = response.json()
    assert second["created"] is True
    assert second["revision"]["number"] == 2
    assert second["revision"]["parent_ids"] == [first["head"]["id"]]
    assert second["revision"]["author"] == "Arjun Rao"

    # The earlier revision still has its original text.
    old = arjun.get(f"/revisions/{first['head']['id']}").json()
    assert old["content"] == first["content"]
    assert NEW_CAP in str(head(arjun, branch)["content"])

    # Restoring old text creates a third revision; revisions 1 and 2 stay unchanged.
    third = save(arjun, branch, second["revision"]["id"], first["content"]).json()
    assert third["revision"]["number"] == 3
    assert NEW_CAP in str(arjun.get(f"/revisions/{second['revision']['id']}").json()["content"])


def test_saved_revisions_cannot_be_changed_in_the_database(ids, db):
    revision_id = db.scalar(select(Revision.id).limit(1))
    with pytest.raises(DBAPIError, match="immutable"):
        db.execute(text("UPDATE revisions SET change_note = 'tampered' WHERE id = :id"), {"id": revision_id})
    db.rollback()
    with pytest.raises(DBAPIError, match="immutable"):
        db.execute(text("DELETE FROM revisions WHERE id = :id"), {"id": revision_id})
    db.rollback()


def test_retried_save_is_applied_once(login, ids, db):
    """A lost 'Saved' reply: the client sends the same operation again."""
    arjun = login("arjun")
    branch = ids.main_branch("SRC-AGREEMENT")
    start = head(arjun, branch)
    edited = replace_text(start["content"], OLD_CAP, NEW_CAP)
    operation = str(uuid.uuid4())

    first = save(arjun, branch, start["head"]["id"], edited, operation).json()
    retry = save(arjun, branch, start["head"]["id"], edited, operation).json()
    assert retry["revision"]["id"] == first["revision"]["id"]
    assert retry["created"] is False
    count = db.scalar(select(func.count()).select_from(Revision).where(Revision.branch_id == uuid.UUID(branch)))
    assert count == 2

    # The same operation ID with different content is refused, not applied.
    other = save(arjun, branch, start["head"]["id"], replace_text(start["content"], OLD_CAP, "INR 9"), operation)
    assert other.status_code == 409
    assert other.json()["detail"]["code"] == "operation_reused"


def test_stale_base_is_rejected_and_nothing_is_overwritten(login, ids):
    arjun, nisha = login("arjun"), login("nisha")
    branch = ids.main_branch("SRC-AGREEMENT")
    start = head(arjun, branch)

    assert save(arjun, branch, start["head"]["id"], replace_text(start["content"], OLD_CAP, NEW_CAP)).status_code == 200
    late = save(nisha, branch, start["head"]["id"], replace_text(start["content"], OLD_CAP, "INR 5,000,000"))
    assert late.status_code == 409
    detail = late.json()["detail"]
    assert detail["code"] == "stale_base" and detail["head_number"] == 2
    assert NEW_CAP in str(head(arjun, branch)["content"])


def test_identical_content_is_acknowledged_without_a_new_revision(login, ids):
    arjun = login("arjun")
    branch = ids.main_branch("SRC-AGREEMENT")
    start = head(arjun, branch)
    response = save(arjun, branch, start["head"]["id"], start["content"]).json()
    assert response["created"] is False
    assert response["revision"]["id"] == start["head"]["id"]


def test_invalid_content_is_rejected(login, ids):
    arjun = login("arjun")
    branch = ids.main_branch("SRC-AGREEMENT")
    start = head(arjun, branch)
    broken = {"type": "doc", "content": [{"type": "table"}]}
    assert save(arjun, branch, start["head"]["id"], broken).status_code == 422


def test_reviewer_and_other_firm_cannot_save(login, ids):
    branch = ids.main_branch("SRC-AGREEMENT")
    kabir, leena = login("kabir"), login("leena")
    start = head(kabir, branch)
    assert start["can_edit"] is False and start["can_comment"] is True
    edited = replace_text(start["content"], OLD_CAP, NEW_CAP)
    assert save(kabir, branch, start["head"]["id"], edited).status_code == 403
    # Another firm gets the same answer as for a branch that does not exist.
    assert leena.get(f"/branches/{branch}").status_code == 404
    assert save(leena, branch, start["head"]["id"], edited).status_code == 404
    assert save(leena, str(uuid.uuid4()), start["head"]["id"], edited).status_code == 404


def test_removed_member_cannot_read_or_save(login, ids):
    maya, nisha = login("maya"), login("nisha")
    branch = ids.main_branch("SRC-AGREEMENT")
    start = head(nisha, branch)
    pending = replace_text(start["content"], OLD_CAP, "INR 5,000,000")

    removed = maya.delete(f"/matters/{ids.matter('A-ACQ-001')}/team/{ids.user('nisha')}")
    assert removed.status_code == 200
    # Her existing login session is still valid, but every request re-checks membership.
    assert save(nisha, branch, start["head"]["id"], pending).status_code == 404
    assert nisha.get(f"/branches/{branch}").status_code == 404
    assert OLD_CAP in str(head(maya, branch)["content"])


def test_export_returns_the_exact_revision(login, ids):
    arjun = login("arjun")
    branch = ids.main_branch("SRC-AGREEMENT")
    start = head(arjun, branch)
    edited = save(arjun, branch, start["head"]["id"], replace_text(start["content"], OLD_CAP, NEW_CAP)).json()

    def exported(revision_id):
        response = arjun.get(f"/revisions/{revision_id}/export")
        assert response.status_code == 200
        return "\n".join(p.text for p in WordDocument(BytesIO(response.content)).paragraphs)

    assert OLD_CAP in exported(start["head"]["id"])
    assert NEW_CAP in exported(edited["revision"]["id"])


def test_activity_log_records_saves_without_document_text(login, ids):
    arjun, leena = login("arjun"), login("leena")
    branch = ids.main_branch("SRC-AGREEMENT")
    start = head(arjun, branch)
    save(arjun, branch, start["head"]["id"], replace_text(start["content"], OLD_CAP, NEW_CAP))
    matter = ids.matter("A-ACQ-001")
    entries = arjun.get(f"/matters/{matter}/activity").json()
    saved = [entry for entry in entries if entry["action"] == "revision.edit"]
    assert saved and saved[0]["actor"] == "Arjun Rao" and saved[0]["revision_id"]
    assert "4,000,000" not in str(entries)
    assert leena.get(f"/matters/{matter}/activity").status_code == 404
