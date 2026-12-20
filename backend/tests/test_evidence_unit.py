"""Unit tests for passage building and the extraction rules (no database needed)."""

from app.blocks import carry_block_ids
from app.docx_editor import import_docx
from app.evidence import Passage, extract, pdf_passages, sentences
from conftest import SAMPLE_DATA


def passage(text, heading=None):
    return [Passage(0, None, "paragraph", heading, text)]


def test_pdf_lines_are_rebuilt_into_headings_and_paragraphs():
    passages = pdf_passages((SAMPLE_DATA / "sources/02_commercial_terms.pdf").read_bytes())
    texts = [(p.kind, p.text) for p in passages]
    assert ("heading", "Notice period") in texts
    assert ("paragraph", "No notice period has been agreed. Please ask the partner to confirm "
                         "the intended number of days.") in texts
    paragraph = next(p for p in passages if p.text.startswith("The business team proposes INR"))
    assert paragraph.heading == "Proposed liability cap" and paragraph.page == 1


def test_sentence_offsets_point_at_the_sentence():
    text = "The cap is INR 3,000,000. This amount is subject to negotiation."
    (start, end, first), (_, _, second) = sentences(text)
    assert text[start:end] == first == "The cap is INR 3,000,000."
    assert second == "This amount is subject to negotiation."


def test_indian_digit_grouping_is_normalised():
    result = extract(passage("The liability cap is INR 18,75,000."), "liability_cap")
    assert result.outcome == "value" and result.normalized == "1875000"


def test_two_amounts_in_one_sentence_are_ambiguous_not_chosen():
    result = extract(passage("Agreement V1 caps liability at INR 3,000,000; the terms propose INR 5,000,000."),
                     "liability_cap")
    assert result.outcome == "ambiguous" and result.value_text is None


def test_missing_notice_is_not_found_and_undecided_is_stated_unknown():
    assert extract(passage("This agreement takes effect on 15 June 2027."), "notice_period").outcome == "not_found"
    assert extract(passage("The notice period is still undecided."), "notice_period").outcome == "stated_unknown"
    days = extract(passage("Written notice must be given at least 30 calendar days before termination."),
                   "notice_period")
    assert (days.outcome, days.value_text) == ("value", "30 days")


def test_dates_need_a_matching_keyword():
    assert extract(passage("Source issued: 14 June 2027."), "effective_date").outcome == "not_found"
    heading_context = extract(passage("The business team proposes 1 July 2027.", "Proposed effective date"),
                              "effective_date")
    assert heading_context.value_text == "1 July 2027" and heading_context.qualifier == "proposed"


def test_block_ids_carry_over_to_the_later_agreement():
    old = import_docx((SAMPLE_DATA / "sources/01_acquisition_agreement_v1.docx").read_bytes())
    new = import_docx((SAMPLE_DATA / "sources/07_acquisition_agreement_v2.docx").read_bytes())
    ids_old = {b["content"][0]["text"]: b["attrs"]["blockId"] for b in old["content"] if b.get("content")}
    carried = carry_block_ids(old, new)
    ids_new = {b["content"][0]["text"]: b["attrs"]["blockId"] for b in carried["content"] if b.get("content")}
    assert ids_new["2. Confidentiality"] == ids_old["3. Confidentiality"]
    assert ids_new["3. Liability cap"] == ids_old["2. Liability cap"]
    cap_old = next(v for k, v in ids_old.items() if "INR 3,000,000" in k)
    cap_new = next(v for k, v in ids_new.items() if "INR 4,000,000" in k)
    assert cap_new == cap_old
    notice = next(v for k, v in ids_new.items() if "30 calendar days" in k)
    assert notice not in ids_old.values()
