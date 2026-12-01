"""Parsing on three trimmed excerpts that follow real filings' heading markup (Apple: one-line
headings; Walmart: headings as table rows; Microsoft: bare "Item 1A" with the title on the next
line, page numbers and a running footer), plus one test per parsing rule."""

import json
from pathlib import Path

import pytest

from secqa.parse import (
    _join_split_headings,
    detect_items,
    html_to_lines,
    parse_filing,
)

pytestmark = pytest.mark.unit
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "filings"


def parse(name, **kw):
    html = (FIXTURES / f"{name}.htm").read_text()
    return parse_filing(html, ticker="X", accession="A-1", fiscal_year=2026, **kw)


@pytest.mark.parametrize("name", ["apple_style", "walmart_style", "microsoft_style"])
def test_fixture_matches_expected_items(name):
    expected = json.loads((FIXTURES / f"{name}.expected.json").read_text())["items"]
    parsed = parse(name)
    got = {
        k: {
            "words": v.words,
            "first_line": v.text.split("\n")[0],
            "last_line": v.text.split("\n")[-1],
        }
        for k, v in parsed.items.items()
    }
    assert got == expected


def test_table_of_contents_is_ignored():
    item1 = parse("apple_style").items["1"]
    assert item1.text.startswith("Business paragraph 0")  # body, not the contents row "| 1"


def test_cross_reference_lines_are_not_headings():
    # "Item 7 of this Annual Report..." starts a line inside Risk Factors; it must stay there
    risk = parse("walmart_style").items["1A"].text
    assert "Item 7 of this Annual Report on Form 10-K discusses our results." in risk
    assert "See Item 1A of this Form 10-K for the risks." in parse("apple_style").items["1"].text


def test_longest_span_wins():
    lines = ["Item 1. Business", "Item 1A. Risk Factors", "Item 1. Business"]
    lines += ["business text"] * 5 + ["Item 1A. Risk Factors"] + ["risk text"] * 3
    spans = detect_items(lines)
    assert spans["1"][:2] == (2, 8) and spans["1A"][:2] == (8, 12)


def test_override_replaces_detection():
    html = (FIXTURES / "apple_style.htm").read_text()
    rule = {"start_regex": r"^Item 7\. Management", "end_regex": r"^Results paragraph 3"}
    parsed = parse_filing(
        html, ticker="X", accession="A-1", fiscal_year=2026, overrides={"A-1": {"7": rule}}
    )
    item7 = parsed.items["7"]
    assert item7.source == "override"
    assert item7.text.split("\n")[-1].startswith("Results paragraph 2")  # stops before line 3


def test_override_that_does_not_match_is_reported():
    rule = {"start_regex": "^no such heading$", "end_regex": "^nor this$"}
    parsed = parse("apple_style", overrides={"A-1": {"7": rule}})
    assert "Item 7: override did not match" in parsed.warnings and "7" not in parsed.items


def test_hidden_xbrl_block_is_removed():
    text = "\n".join(v.text for v in parse("apple_style").items.values())
    assert "fasb.org" not in text and "P1Y" not in text


def test_hidden_prose_outside_xbrl_is_flagged():
    notes = []
    words = " ".join(["word"] * 60)
    html_to_lines(f'<div style="display:none"><p>{words}</p></div><p>visible</p>', notes)
    assert notes and "hidden" in notes[0]


def test_financial_tables_skipped_text_tables_kept():
    text = parse("walmart_style").items
    assert "680,985" not in text["7"].text
    assert "Walmart U.S. | Supercenters and discount stores" in text["1"].text


def test_page_numbers_and_running_footers_removed():
    lines = [ln for v in parse("microsoft_style").items.values() for ln in v.text.split("\n")]
    assert not any(ln.isdigit() for ln in lines)
    assert not any("Microsoft 2026 Form 10-K" in ln for ln in lines)


def test_short_repeated_sentences_are_kept():
    lines = html_to_lines(
        "".join(f"<p>Not applicable to this item number {i}.</p>" for i in range(6))
    )
    assert len(lines) == 6  # sentences, not a running header


def test_split_headings_are_joined():
    joined = _join_split_headings(["Item", "1A.", "Risk Factors", "text"])
    assert joined[0] == "Item 1A. Risk Factors"


def test_short_required_items_mark_the_filing():
    parsed = parse("apple_style")  # fixture items are far below 500 words
    assert parsed.needs_attention and "Item 1: only 88 words" in parsed.warnings


def test_repeated_page_headings_inside_an_item_are_removed():
    from secqa.parse import _strip_repeated_heading

    title = "Risk Factors"
    assert _strip_repeated_heading("Item 1A. Risk Factors (Continued)", "1A", title) is None
    assert _strip_repeated_heading("Item 1A", "1A", title) is None  # bare page footer
    assert _strip_repeated_heading("ITEM 1A. RISK FACTORS", "1A", title) is None
    # a footer joined to a real subheading keeps the subheading
    assert _strip_repeated_heading("Item 1 LinkedIn", "1", "Business") == "LinkedIn"
    # other items' headings and ordinary text are untouched
    assert _strip_repeated_heading("Item 7 of this report", "1A", title) == "Item 7 of this report"
    assert _strip_repeated_heading("Our risks include", "1A", title) == "Our risks include"
