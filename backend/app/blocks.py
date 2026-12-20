"""Helpers for the editor's document JSON, organised around stable paragraph IDs.

Every paragraph, heading and list-item paragraph carries `attrs.blockId`. Comments,
comparisons and (later) merges refer to blocks by this ID, not by position, so a
paragraph can move without losing what is attached to it.
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass
class Block:
    id: str
    kind: str  # heading | paragraph | list_item
    text: str
    node: dict  # the JSON node itself, so callers can update attrs in place


def block_text(node: dict) -> str:
    """Plain text of a block. Hard line breaks count as nothing, matching the editor's
    `textBetween(from, to, "", "")`, so client offsets and quotes agree with the server."""
    return "".join(item.get("text", "") for item in node.get("content", []) if item.get("type") == "text")


def iter_blocks(doc: dict) -> list[Block]:
    blocks = []
    for node in doc.get("content", []):
        kind = node.get("type")
        if kind in ("paragraph", "heading"):
            blocks.append(Block(node.get("attrs", {}).get("blockId"), kind, block_text(node), node))
        elif kind in ("bulletList", "orderedList"):
            for item in node.get("content", []):
                for paragraph in item.get("content", []):
                    blocks.append(Block(paragraph.get("attrs", {}).get("blockId"), "list_item",
                                        block_text(paragraph), paragraph))
    return blocks


_CLAUSE_NUMBER = re.compile(r"^\s*(?:clause\s+)?\d+(?:\.\d+)*[.)]?\s+", re.IGNORECASE)


def normalise(text: str) -> str:
    return " ".join(text.replace("’", "'").split()).casefold()


def without_clause_number(text: str) -> str:
    return normalise(_CLAUSE_NUMBER.sub("", text))


def _sections(blocks: list[Block]) -> list[str]:
    """The (number-free) heading each block sits under, used to pair edited paragraphs."""
    current, result = "", []
    for block in blocks:
        if block.kind == "heading":
            current = without_clause_number(block.text)
            result.append(current)
        else:
            result.append(current)
    return result


def carry_block_ids(old_doc: dict, new_doc: dict) -> dict:
    """Give blocks of a newly imported source the IDs of the matching blocks in the current
    draft, so comments on unchanged or moved paragraphs stay attached.

    Matching is one-to-one and conservative, in three passes:
    1. identical text (a moved but unchanged paragraph keeps its ID);
    2. headings with the same title once clause numbers are removed ("3. Liability cap"
       matches "2. Liability cap");
    3. paragraphs under the same matched heading: the only remaining pair, or pairs that
       are at least 60% similar. These keep their ID but their text changed, so comments
       on them are reported as "text changed — needs review".
    Anything else keeps its new ID: comments on removed paragraphs become unresolved.
    """
    old_blocks, new_blocks = iter_blocks(old_doc), iter_blocks(new_doc)
    old_sections, new_sections = _sections(old_blocks), _sections(new_blocks)
    matched_old: set[int] = set()
    pairs: dict[int, int] = {}  # new index -> old index

    def pair(new_index: int, old_index: int) -> None:
        pairs[new_index] = old_index
        matched_old.add(old_index)

    # Pass 1: identical text, same kind.
    for n, new in enumerate(new_blocks):
        key = normalise(new.text)
        if not key:
            continue
        for o, old in enumerate(old_blocks):
            if o not in matched_old and old.kind == new.kind and normalise(old.text) == key:
                pair(n, o)
                break

    # Pass 2: headings with the same number-free title.
    for n, new in enumerate(new_blocks):
        if n in pairs or new.kind != "heading":
            continue
        key = without_clause_number(new.text)
        for o, old in enumerate(old_blocks):
            if o not in matched_old and old.kind == "heading" and without_clause_number(old.text) == key:
                pair(n, o)
                break

    # Pass 3: remaining paragraphs within the same section.
    for section in {s for s in new_sections if s}:
        new_left = [n for n, b in enumerate(new_blocks)
                    if n not in pairs and b.kind != "heading" and new_sections[n] == section]
        old_left = [o for o, b in enumerate(old_blocks)
                    if o not in matched_old and b.kind != "heading" and old_sections[o] == section]
        if not new_left or not old_left:
            continue
        if len(new_left) == 1 and len(old_left) == 1:
            pair(new_left[0], old_left[0])
            continue
        scored = sorted(
            ((SequenceMatcher(None, normalise(new_blocks[n].text), normalise(old_blocks[o].text)).ratio(), n, o)
             for n in new_left for o in old_left),
            reverse=True,
        )
        for ratio, n, o in scored:
            if ratio >= 0.6 and n not in pairs and o not in matched_old:
                pair(n, o)

    for n, o in pairs.items():
        new_blocks[n].node.setdefault("attrs", {})["blockId"] = old_blocks[o].id
    return new_doc
