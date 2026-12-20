"""Review table: values with their exact source version and sentence, conflicts, unknowns,
older versions after replacement, and lawyer corrections that are not approvals."""

from sqlalchemy import update

from app.models import SourceRevision
from helpers import upload_new_source


def table(client, matter, *document_ids):
    response = client.get(f"/matters/{matter}/review-table", params={"document_ids": list(document_ids)})
    assert response.status_code == 200, response.text
    return {row["field"]: row for row in response.json()["fields"]}


def current(row, document_id):
    (entry,) = [e for e in row["entries"] if e["document_id"] == document_id and e["is_current"]]
    return entry


def test_first_agreement_and_commercial_terms_conflict(login, ids):
    maya = login("maya")
    matter, agreement, terms = ids.matter("A-ACQ-001"), ids.document("SRC-AGREEMENT"), ids.document("SRC-TERMS")
    rows = table(maya, matter, agreement, terms)

    effective = rows["effective_date"]
    assert effective["status"] == "different"
    assert current(effective, agreement)["value_text"] == "15 June 2027"
    assert current(effective, terms)["value_text"] == "1 July 2027"
    assert current(effective, terms)["qualifier"] == "proposed"

    cap = rows["liability_cap"]
    assert cap["status"] == "different"
    assert current(cap, agreement)["value_text"] == "INR 3,000,000"
    assert current(cap, terms)["value_text"] == "INR 5,000,000"

    notice = rows["notice_period"]
    assert notice["status"] == "unknown" and "not 0 days" in notice["status_label"]
    assert current(notice, agreement)["outcome"] == "not_found"
    assert current(notice, terms)["outcome"] == "stated_unknown"
    assert all(e["value_text"] is None for e in notice["entries"])
    assert "0" not in notice["status_label"].replace("not 0 days", "")


def test_each_value_links_to_its_exact_sentence(login, ids):
    maya = login("maya")
    agreement = ids.document("SRC-AGREEMENT")
    rows = table(maya, ids.matter("A-ACQ-001"), agreement)
    (citation,) = current(rows["effective_date"], agreement)["citations"]
    assert citation["sentence"] == "This agreement takes effect on 15 June 2027."
    assert citation["heading"] == "1. Effective date"

    passages = maya.get(f"/documents/{agreement}/sources/1/passages").json()["passages"]
    text = passages[citation["ordinal"]]["text"]
    assert text[citation["start"]:citation["end"]] == citation["sentence"]


def test_pdf_citations_include_the_page(login, ids):
    maya = login("maya")
    terms = ids.document("SRC-TERMS")
    rows = table(maya, ids.matter("A-ACQ-001"), terms)
    (citation,) = current(rows["liability_cap"], terms)["citations"]
    assert citation["page"] == 1 and citation["heading"] == "Proposed liability cap"
    assert citation["sentence"] == "The business team proposes INR 5,000,000 as the aggregate liability cap."


def test_later_agreement_keeps_old_findings_on_the_old_version(login, ids, sample_file):
    arjun = login("arjun")
    matter, agreement, terms = ids.matter("A-ACQ-001"), ids.document("SRC-AGREEMENT"), ids.document("SRC-TERMS")
    upload_new_source(arjun, agreement, sample_file("07_acquisition_agreement_v2.docx"))
    rows = table(arjun, matter, agreement, terms)

    assert current(rows["effective_date"], agreement)["value_text"] == "1 July 2027"
    assert current(rows["liability_cap"], agreement)["value_text"] == "INR 4,000,000"
    assert current(rows["notice_period"], agreement)["value_text"] == "30 days"
    assert rows["effective_date"]["status"] == "consistent"
    assert rows["liability_cap"]["status"] == "different"
    assert rows["notice_period"]["status"] == "partial"

    (older,) = [e for e in rows["effective_date"]["entries"] if e["document_id"] == agreement and not e["is_current"]]
    assert older["source_version"] == 1 and older["version_label"] == "Older version"
    assert older["citations"][0]["sentence"] == "This agreement takes effect on 15 June 2027."
    old_passages = arjun.get(f"/documents/{agreement}/sources/1/passages").json()
    assert old_passages["is_latest"] is False and old_passages["latest_version"] == 2
    assert any("15 June 2027" in p["text"] for p in old_passages["passages"])


def test_lawyer_correction_is_labelled_and_not_an_approval(login, ids):
    arjun = login("arjun")
    matter, agreement, terms = ids.matter("A-ACQ-001"), ids.document("SRC-AGREEMENT"), ids.document("SRC-TERMS")
    response = arjun.post(f"/matters/{matter}/corrections",
                          json={"field": "liability_cap", "value": "INR 40,00,000", "note": "Per amendment request."})
    assert response.status_code == 201, response.text

    cap = table(arjun, matter, agreement, terms)["liability_cap"]
    correction = cap["correction"]
    assert correction["value_text"] == "INR 4,000,000" and correction["author"] == "Arjun Rao"
    assert correction["approved"] is False and "not partner approval" in correction["label"]
    # The document values and their sources are unchanged and still visible.
    assert current(cap, agreement)["value_text"] == "INR 3,000,000"
    assert current(cap, terms)["value_text"] == "INR 5,000,000"
    assert cap["status"] == "different"


def test_correction_validation_and_permissions(login, ids):
    matter = ids.matter("A-ACQ-001")
    arjun, kabir, leena = login("arjun"), login("kabir"), login("leena")
    assert arjun.post(f"/matters/{matter}/corrections",
                      json={"field": "notice_period", "value": "soon"}).status_code == 422
    assert kabir.post(f"/matters/{matter}/corrections",
                      json={"field": "notice_period", "value": "30 days"}).status_code == 403
    assert leena.post(f"/matters/{matter}/corrections",
                      json={"field": "notice_period", "value": "30 days"}).status_code == 404


def test_review_table_and_passages_are_case_scoped(login, ids):
    maya, leena = login("maya"), login("leena")
    sahyadri, agreement = ids.matter("A-ACQ-001"), ids.document("SRC-AGREEMENT")
    malabar_doc = ids.document("SRC-MALABAR-AGREEMENT")
    assert leena.get(f"/matters/{sahyadri}/review-table", params={"document_ids": [agreement]}).status_code == 404
    assert leena.get(f"/documents/{agreement}/sources/1/passages").status_code == 404
    # A document from another case cannot be pulled into this case's table.
    assert maya.get(f"/matters/{sahyadri}/review-table", params={"document_ids": [malabar_doc]}).status_code == 404
    assert maya.get(f"/documents/{malabar_doc}/sources/1/passages").status_code == 404


def test_unreadable_source_is_labelled_source_unavailable(login, ids, db):
    maya = login("maya")
    terms = ids.document("SRC-TERMS")
    db.execute(update(SourceRevision).where(SourceRevision.document_id == terms).values(ciphertext=b"damaged"))
    db.commit()
    rows = table(maya, ids.matter("A-ACQ-001"), terms)
    entry = current(rows["liability_cap"], terms)
    assert entry["available"] is False and entry["availability_label"] == "Source unavailable"
    assert maya.get(f"/documents/{terms}/sources/1/passages").status_code == 503
