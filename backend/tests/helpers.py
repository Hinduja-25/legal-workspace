"""Small helpers for driving the editor API in tests."""

import copy
import uuid

from app.blocks import iter_blocks


def head(client, branch_id: str) -> dict:
    response = client.get(f"/branches/{branch_id}")
    assert response.status_code == 200, response.text
    return response.json()


def save(client, branch_id: str, base_revision_id: str | None, content: dict, operation_id: str | None = None):
    return client.put(f"/branches/{branch_id}/revisions", json={
        "operation_id": operation_id or str(uuid.uuid4()),
        "base_revision_id": base_revision_id,
        "content": content,
    })


def block_containing(content: dict, text: str):
    matches = [block for block in iter_blocks(content) if text in block.text]
    assert len(matches) == 1, f"expected one block containing {text!r}, found {len(matches)}"
    return matches[0]


def replace_text(content: dict, old: str, new: str) -> dict:
    """Return a copy of the document with `old` replaced inside the one block containing it."""
    content = copy.deepcopy(content)
    block = block_containing(content, old)
    for node in block.node.get("content", []):
        if node.get("type") == "text" and old in node["text"]:
            node["text"] = node["text"].replace(old, new)
            return content
    raise AssertionError(f"{old!r} spans several text runs")


def remove_block(content: dict, text: str) -> dict:
    content = copy.deepcopy(content)
    target = block_containing(content, text).node
    content["content"] = [node for node in content["content"] if node is not target]
    return content


def move_to_end(content: dict, *texts: str) -> dict:
    """Move the top-level blocks containing `texts` (in this order) to the end, keeping their IDs."""
    content = copy.deepcopy(content)
    moving = [block_containing(content, text).node for text in texts]
    content["content"] = [node for node in content["content"] if all(node is not m for m in moving)] + moving
    return content


def upload_new_source(client, document_id: int, path) -> dict:
    with open(path, "rb") as handle:
        response = client.post(f"/documents/{document_id}/sources", files={
            "file": (path.name, handle, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        })
    assert response.status_code == 201, response.text
    return response.json()
