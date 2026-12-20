from hashlib import sha256
from io import BytesIO
import re
from uuid import NAMESPACE_URL, UUID, uuid5

from docx import Document
from docx.oxml.ns import qn
from docx.text.hyperlink import Hyperlink
from docx.text.paragraph import Paragraph


def inline_content(paragraph):
    inline = []
    for item in paragraph.iter_inner_content():
        runs = item.runs if isinstance(item, Hyperlink) else [item]
        for run in runs:
            marks = []
            if run.bold or run.font.cs_bold:
                marks.append({"type": "bold"})
            if run.italic or run.font.cs_italic:
                marks.append({"type": "italic"})
            for index, part in enumerate(run.text.split("\n")):
                if index:
                    inline.append({"type": "hardBreak"})
                if part:
                    node = {"type": "text", "text": part}
                    if marks:
                        node["marks"] = marks
                    inline.append(node)
    return inline


def list_info(paragraph, numbering):
    style = paragraph.style.name
    num = paragraph._p.find("w:pPr/w:numPr", paragraph._p.nsmap)
    if num is not None and num.numId is not None and num.numId.val:
        if num.ilvl is not None and num.ilvl.val != 0:
            raise ValueError("Nested Word lists are not supported by this editor.")
        num_id = num.numId.val
        instance = numbering.num_having_numId(num_id)
        abstract_id = instance.abstractNumId.val
        levels = numbering.xpath(f'./w:abstractNum[@w:abstractNumId="{abstract_id}"]/w:lvl[@w:ilvl="0"]')
        if not levels:
            raise ValueError("This numbering definition is not supported.")
        fmt = levels[0].find(qn("w:numFmt")).get(qn("w:val"))
        if fmt not in ("decimal", "bullet"):
            raise ValueError("Choose a document with decimal numbering or bullets.")
        start = instance.xpath('./w:lvlOverride[@w:ilvl="0"]/w:startOverride')
        if not start:
            start = levels[0].findall(qn("w:start"))
        return ("bulletList" if fmt == "bullet" else "orderedList", num_id,
                int(start[0].get(qn("w:val"))) if start else 1)
    if style in ("List Bullet", "List Number"):
        return ("bulletList" if style == "List Bullet" else "orderedList", style, 1)
    return None


def import_docx(data: bytes) -> dict:
    word = Document(BytesIO(data))
    fingerprint = sha256(data).hexdigest()
    blocks = []
    previous = None
    for index, p in enumerate(word.iter_inner_content()):
        if not isinstance(p, Paragraph):
            raise ValueError("Tables are supported in source preview only.")
        attrs = {"blockId": str(uuid5(NAMESPACE_URL, f"{fingerprint}:{index}"))}
        paragraph = {"type": "paragraph", "attrs": attrs, "content": inline_content(p)}
        info = list_info(p, word.part.numbering_part.element)
        if info:
            kind, _, start = info
            if info != previous:
                group = {"type": kind, "content": []}
                if kind == "orderedList":
                    group["attrs"] = {"start": start}
                blocks.append(group)
            blocks[-1]["content"].append({"type": "listItem", "content": [paragraph]})
        else:
            style = p.style.name
            if style == "Title" or re.fullmatch(r"Heading [1-6]", style):
                paragraph["type"] = "heading"
                attrs["level"] = 1 if style == "Title" else int(style[-1])
                attrs["wordTitle"] = style == "Title"
            blocks.append(paragraph)
        previous = info
    if not blocks:
        blocks.append({"type": "paragraph", "attrs": {"blockId": str(uuid5(NAMESPACE_URL, fingerprint))}})
    return {"type": "doc", "content": blocks}


def validate_content(doc):
    """Accept the same flat-list schema that the editor and DOCX exporter use."""
    seen = set()

    def check(value, reason):
        if not value:
            raise ValueError(reason)

    def children(node, allowed, *, required=False):
        items = node.get("content", [])
        check(isinstance(items, list) and (items or not required), "Invalid block content.")
        for child in items:
            check(isinstance(child, dict) and child.get("type") in allowed, "Unsupported editor node.")
        return items

    def paragraph(node):
        attrs = node.get("attrs", {})
        check(isinstance(attrs, dict), "Invalid paragraph attributes.")
        ident = attrs.get("blockId")
        check(isinstance(ident, str) and len(ident) == 36, "Missing paragraph identifier.")
        UUID(ident)
        check(ident not in seen, "Duplicate paragraph identifier.")
        seen.add(ident)
        if node["type"] == "heading":
            level = attrs.get("level")
            check(type(level) is int and 1 <= level <= 6, "Invalid heading level.")
        for run in children(node, ("text", "hardBreak")):
            if run["type"] == "text":
                text = run.get("text")
                check(isinstance(text, str) and text and not re.search(
                    r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", text
                ), "Invalid Word text.")
            marks = run.get("marks", [])
            check(isinstance(marks, list) and all(isinstance(m, dict) and m.get("type")
                  in ("bold", "italic") for m in marks), "Unsupported text formatting.")

    check(doc.get("type") == "doc", "Expected an editor document.")
    for block in children(doc, ("paragraph", "heading", "orderedList", "bulletList"), required=True):
        if block["type"] in ("paragraph", "heading"):
            paragraph(block)
            continue
        attrs = block.get("attrs", {})
        check(isinstance(attrs, dict), "Invalid list attributes.")
        start = attrs.get("start", 1)
        check(type(start) is int and 1 <= start <= 2147483647, "Invalid list start.")
        check(attrs.get("type") in (None, "1"), "Use decimal numbering.")
        for item in children(block, ("listItem",), required=True):
            paras = children(item, ("paragraph",), required=True)
            check(len(paras) == 1, "Each list item must contain one paragraph.")
            paragraph(paras[0])


def write_runs(paragraph, block):
    for inline in block.get("content", []):
        run = paragraph.add_run(inline.get("text", ""))
        if inline["type"] == "hardBreak":
            run.add_break()
        for mark in inline.get("marks", []):
            if mark["type"] == "bold":
                run.bold = run.font.cs_bold = True
            if mark["type"] == "italic":
                run.italic = run.font.cs_italic = True


def export_docx(content: dict) -> bytes:
    validate_content(content)
    word = Document()
    numbering = word.part.numbering_part.element
    for block in content["content"]:
        kind = block["type"]
        attrs = block.get("attrs", {})
        if kind in ("bulletList", "orderedList"):
            style = "List Bullet" if kind == "bulletList" else "List Number"
            style_id = word.styles[style].element.pPr.numPr.numId.val
            abstract_id = numbering.num_having_numId(style_id).abstractNumId.val
            num = numbering.add_num(abstract_id)
            num.add_lvlOverride(ilvl=0).add_startOverride(attrs.get("start", 1))
            for item in block["content"]:
                p = word.add_paragraph(style=style)
                props = p._p.get_or_add_pPr().get_or_add_numPr()
                props.get_or_add_numId().val = num.numId
                props.get_or_add_ilvl().val = 0
                write_runs(p, item["content"][0])
        else:
            style = "Normal"
            if kind == "heading":
                style = "Title" if attrs.get("wordTitle") and attrs["level"] == 1 else f"Heading {attrs['level']}"
            write_runs(word.add_paragraph(style=style), block)
    buffer = BytesIO()
    word.save(buffer)
    return buffer.getvalue()
