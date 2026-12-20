from io import BytesIO
from pathlib import Path
import unittest

from docx import Document

from app.docx_editor import export_docx, import_docx


FIXTURE = Path(__file__).resolve().parents[2] / "sample_data/sources/03_bilingual_client_note.docx"


class BilingualDocxTest(unittest.TestCase):
    def test_edit_export_and_reopen(self):
        original = Document(FIXTURE)
        draft = import_docx(FIXTURE.read_bytes())
        suffix = " Reviewed / समीक्षा की गई।"
        draft["content"][2]["content"][-1]["text"] += suffix

        data = export_docx(draft)
        reopened = Document(BytesIO(data))
        self.assertEqual(len(reopened.paragraphs), len(original.paragraphs))
        for index, (before, after) in enumerate(zip(original.paragraphs, reopened.paragraphs)):
            with self.subTest(paragraph=index):
                self.assertEqual(after.style.name, before.style.name)
                self.assertEqual(after.text, before.text + (suffix if index == 2 else ""))
                self.assertEqual(
                    [(bool(r.bold), bool(r.italic)) for r in after.runs],
                    [(bool(r.bold), bool(r.italic)) for r in before.runs],
                )

        self.assertEqual(reopened.paragraphs[8].text, "Preserve this exact line: सूचना की अवधि अभी तय नहीं हुई है।")
        self.assertTrue(reopened.paragraphs[10].runs[0].bold)
        self.assertTrue(reopened.paragraphs[10].runs[1].italic)
        lists = import_docx(data)["content"][-2:]
        self.assertEqual([group["type"] for group in lists], ["bulletList", "orderedList"])
        self.assertEqual([len(group["content"]) for group in lists], [2, 2])
        self.assertEqual(lists[1]["attrs"]["start"], 1)
