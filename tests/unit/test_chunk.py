"""Chunking rules, with whitespace word count standing in for the model tokenizer."""

import hashlib
from datetime import date

import pytest

from secqa.chunk import MAX_TOKENS, chunk_item, label

pytestmark = pytest.mark.unit


def count(text):
    return len(text.split())


def chunk(item, paragraphs, **kw):
    return chunk_item(
        company="Target Corporation",
        ticker="TGT",
        fiscal_year=2025,
        period_end=date(2025, 2, 1),
        accession="A-1",
        item=item,
        item_title={"1A": "Risk Factors", "7": "MD&A"}.get(item, "Business"),
        text="\n".join(paragraphs),
        count=count,
        **kw,
    )


def para(n, word="word"):
    return " ".join([word] * n) + "."


def test_label_line_matches_the_brief():
    assert label("Target Corporation", date(2025, 2, 1), "1A", "Risk Factors") == (
        "Target Corporation 10-K, year ending Feb 1 2025, Item 1A Risk Factors"
    )


def test_every_chunk_starts_with_the_label_and_hashes_its_text():
    chunks = chunk("1", [para(200), para(200), para(200)])
    for c in chunks:
        assert c.text.startswith("Target Corporation 10-K, year ending Feb 1 2025, Item 1 Business")
        assert c.content_hash == hashlib.sha256(c.text.encode()).hexdigest()
    assert [c.position for c in chunks] == list(range(len(chunks)))


def test_no_chunk_exceeds_the_maximum_even_for_a_huge_paragraph():
    huge = " ".join(f"Sentence number {i} has some words in it." for i in range(300))
    chunks = chunk("7", [huge])
    assert len(chunks) > 1 and all(c.token_count <= MAX_TOKENS for c in chunks)


def test_neighbours_share_one_paragraph():
    paragraphs = [para(150, f"p{i}") for i in range(6)]
    chunks = chunk("7", paragraphs)
    assert len(chunks) >= 2
    first_body = chunks[0].text.split("\n")[1:]
    second_body = chunks[1].text.split("\n")[1:]
    assert first_body[-1] == second_body[0]  # one paragraph of overlap


def test_small_tail_is_merged_into_its_neighbour():
    chunks = chunk("7", [para(300), para(10)])
    assert len(chunks) == 1 and chunks[0].text.endswith(para(10))


def test_risk_headings_start_chunks_and_are_stored():
    paragraphs = [
        "Competition could hurt our results.",
        para(120, "compete"),
        "Supply chain disruption could hurt our results.",
        para(120, "supply"),
    ]
    chunks = chunk("1A", paragraphs)
    assert [c.heading for c in chunks] == [paragraphs[0], paragraphs[2]]
    assert "supply" not in chunks[0].text  # no overlap across two risks


def test_long_risk_repeats_its_heading_on_continuation_chunks():
    heading = "Cyber attacks could disrupt our operations."
    chunks = chunk("1A", [heading, *[para(150, f"p{i}") for i in range(5)]])
    assert len(chunks) > 1
    assert all(c.heading == heading and c.text.split("\n")[1] == heading for c in chunks)


def test_bullets_are_not_risk_headings():
    paragraphs = [
        "Pandemics could hurt our business.",
        para(60, "intro"),
        "•Decreased retail traffic;",
        "•Reduced consumer demand for, or spend on, our products and other effects;",
    ]
    chunks = chunk("1A", paragraphs)
    assert len(chunks) == 1 and chunks[0].heading == paragraphs[0]


def test_tiny_category_title_is_folded_into_the_next_risk():
    paragraphs = [
        "STRATEGIC AND COMPETITIVE RISKS",
        "Competition among platforms",
        para(120, "compete"),
    ]
    chunks = chunk("1A", paragraphs)
    assert len(chunks) == 1
    assert "STRATEGIC AND COMPETITIVE RISKS" in chunks[0].text
