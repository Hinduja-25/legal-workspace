"""Import the bilingual client note, edit it through the API, export it, reopen it."""

from io import BytesIO

from docx import Document as WordDocument

from app.models import Document
from helpers import head, replace_text, save
from sqlalchemy import select

HINDI_LINE = "Preserve this exact line: सूचना की अवधि अभी तय नहीं हुई है।"


def test_bilingual_note_survives_edit_export_and_reopen(login, ids, db, sample_file):
    arjun = login("arjun")
    branch = ids.main_branch("SRC-CLIENT-NOTE")
    state = head(arjun, branch)
    edited = replace_text(state["content"], "The notice period is still undecided.",
                          "The notice period is still undecided. Reviewed / समीक्षा की गई।")
    saved = save(arjun, branch, state["head"]["id"], edited).json()

    response = arjun.get(f"/revisions/{saved['revision']['id']}/export")
    assert response.status_code == 200
    reopened = WordDocument(BytesIO(response.content))
    original = WordDocument(sample_file("03_bilingual_client_note.docx"))

    assert [p.style.name for p in reopened.paragraphs] == [p.style.name for p in original.paragraphs]
    texts = [p.text for p in reopened.paragraphs]
    assert HINDI_LINE in texts
    assert any("Reviewed / समीक्षा की गई।" in text for text in texts)
    assert "हिन्दी" in texts and "Client instructions / ग्राहक के निर्देश" in texts

    formatted = next(p for p in reopened.paragraphs if p.text.startswith("Confidentiality / गोपनीयता"))
    assert formatted.runs[0].bold and formatted.runs[1].italic
    bullets = [p.text for p in reopened.paragraphs if p.style.name == "List Bullet"]
    numbered = [p.text for p in reopened.paragraphs if p.style.name == "List Number"]
    assert len(bullets) == 2 and len(numbered) == 2
    assert all(p._p.pPr.numPr is not None for p in reopened.paragraphs if p.style.name.startswith("List"))

    # The uploaded original is unchanged.
    document = db.scalar(select(Document).where(Document.source_key == "SRC-CLIENT-NOTE"))
    original_download = arjun.get(f"/documents/{document.id}/sources/1/download")
    assert original_download.content == sample_file("03_bilingual_client_note.docx").read_bytes()
