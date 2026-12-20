"""Comments keep their document, branch, revision and paragraph; moves keep them attached,
deletions leave them visibly unresolved, and importing the later agreement shows which
comments still apply."""

from helpers import block_containing, head, move_to_end, remove_block, replace_text, save, upload_new_source

CAP_QUOTE = "INR 3,000,000"
CONFIDENTIALITY_QUOTE = "three years from the effective date"
CLOSING_QUOTE = "Partner approval is pending."


def add_comment(client, branch, state, text, quote=None, body="Please check against the commercial terms."):
    block = block_containing(state["content"], text)
    payload = {"revision_id": state["head"]["id"], "block_id": block.id, "body": body}
    if quote:
        start = block.text.index(quote)
        payload |= {"quote": quote, "start_offset": start, "end_offset": start + len(quote)}
    return client.post(f"/branches/{branch}/comments", json=payload)


def statuses(client, branch):
    response = client.get(f"/branches/{branch}/comments")
    assert response.status_code == 200, response.text
    return {comment["quote"] or comment["body"]: comment for comment in response.json()["comments"]}


def test_reviewer_comments_resolves_and_reopens(login, ids):
    kabir = login("kabir")
    branch = ids.main_branch("SRC-AGREEMENT")
    state = head(kabir, branch)

    created = add_comment(kabir, branch, state, CAP_QUOTE, quote=CAP_QUOTE)
    assert created.status_code == 201, created.text
    comment = created.json()
    assert comment["author"] == "Kabir Das" and comment["status"] == "open"
    assert comment["branch_id"] == branch and comment["revision_id"] == state["head"]["id"]
    assert comment["document_id"] == ids.document("SRC-AGREEMENT")
    assert comment["anchor"]["status"] == "attached"

    resolved = kabir.post(f"/comments/{comment['id']}/resolve").json()
    assert resolved["status"] == "resolved" and resolved["resolved_by"] == "Kabir Das"
    reopened = kabir.post(f"/comments/{comment['id']}/reopen").json()
    assert reopened["status"] == "open" and reopened["resolved_by"] is None


def test_paragraph_comment_without_a_quote(login, ids):
    kabir = login("kabir")
    branch = ids.main_branch("SRC-AGREEMENT")
    response = add_comment(kabir, branch, head(kabir, branch), CAP_QUOTE, body="Clause 2 needs partner review.")
    assert response.status_code == 201
    assert response.json()["quote"] is None


def test_quote_must_exist_in_the_saved_paragraph(login, ids):
    kabir = login("kabir")
    branch = ids.main_branch("SRC-AGREEMENT")
    state = head(kabir, branch)
    block = block_containing(state["content"], CAP_QUOTE)
    response = kabir.post(f"/branches/{branch}/comments", json={
        "revision_id": state["head"]["id"], "block_id": block.id, "body": "x",
        "quote": "INR 9,999", "start_offset": 0, "end_offset": 9,
    })
    assert response.status_code == 409


def test_other_firm_and_unassigned_users_cannot_see_or_add_comments(login, ids):
    kabir, leena = login("kabir"), login("leena")
    branch = ids.main_branch("SRC-AGREEMENT")
    state = head(kabir, branch)
    comment = add_comment(kabir, branch, state, CAP_QUOTE, quote=CAP_QUOTE).json()

    assert leena.get(f"/branches/{branch}/comments").status_code == 404
    assert add_comment(leena, branch, state, CAP_QUOTE).status_code == 404
    assert leena.post(f"/comments/{comment['id']}/resolve").status_code == 404


def test_move_edit_and_delete_update_comment_locations(login, ids):
    kabir, arjun = login("kabir"), login("arjun")
    branch = ids.main_branch("SRC-AGREEMENT")
    state = head(kabir, branch)
    for text, quote in ((CAP_QUOTE, CAP_QUOTE), (CONFIDENTIALITY_QUOTE, CONFIDENTIALITY_QUOTE),
                        (CLOSING_QUOTE, CLOSING_QUOTE)):
        assert add_comment(kabir, branch, state, text, quote=quote).status_code == 201

    # Move the liability clause (heading + paragraph) to the end: its comment follows it.
    moved = move_to_end(state["content"], "2. Liability cap", CAP_QUOTE)
    response = save(arjun, branch, state["head"]["id"], moved).json()
    after_move = statuses(kabir, branch)
    assert after_move[CAP_QUOTE]["anchor"]["status"] == "moved"
    assert after_move[CAP_QUOTE]["anchor"]["block_index"] == len(moved["content"]) - 1

    # Change the quoted words: the comment stays on its paragraph but asks for review.
    changed = replace_text(moved, "three years", "five years")
    response = save(arjun, branch, response["revision"]["id"], changed).json()
    assert statuses(kabir, branch)[CONFIDENTIALITY_QUOTE]["anchor"]["status"] == "text_changed"

    # Delete the closing paragraph: the comment is kept, its location unresolved.
    deleted = remove_block(changed, CLOSING_QUOTE)
    save(arjun, branch, response["revision"]["id"], deleted)
    after_delete = statuses(kabir, branch)
    closing = after_delete[CLOSING_QUOTE]
    assert closing["anchor"]["status"] == "unresolved" and closing["anchor"]["block_index"] is None
    assert closing["body"] and closing["status"] == "open"

    # Checked against the first revision, the same comments are still attached there.
    first = kabir.get(f"/branches/{branch}/comments", params={"revision_id": state["head"]["id"]}).json()
    assert {c["anchor"]["status"] for c in first["comments"]} == {"attached"}


def test_importing_the_later_agreement_shows_which_comments_still_apply(login, ids, sample_file):
    kabir, arjun = login("kabir"), login("arjun")
    branch = ids.main_branch("SRC-AGREEMENT")
    state = head(kabir, branch)
    for text in (CAP_QUOTE, CONFIDENTIALITY_QUOTE, CLOSING_QUOTE):
        assert add_comment(kabir, branch, state, text, quote=text).status_code == 201

    source = upload_new_source(arjun, ids.document("SRC-AGREEMENT"), sample_file("07_acquisition_agreement_v2.docx"))
    assert source["version"] == 2 and source["replaces_version"] == 1
    imported = arjun.post(f"/branches/{branch}/import-source", json={
        "operation_id": "8f1d2c3a-0000-4000-8000-000000000007",
        "base_revision_id": state["head"]["id"], "source_version": 2,
    })
    assert imported.status_code == 200, imported.text
    assert imported.json()["revision"]["kind"] == "source_import"
    assert imported.json()["revision"]["source_version"] == 2

    result = statuses(kabir, branch)
    # Confidentiality is unchanged but is now clause 2: still valid.
    assert result[CONFIDENTIALITY_QUOTE]["anchor"]["status"] in ("attached", "moved")
    # The cap changed to INR 4,000,000: same clause, needs another review.
    assert result[CAP_QUOTE]["anchor"]["status"] == "text_changed"
    # The closing paragraph no longer exists: kept, location unresolved.
    assert result[CLOSING_QUOTE]["anchor"]["status"] == "unresolved"
