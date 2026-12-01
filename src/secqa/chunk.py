"""Cut each parsed item into labelled chunks for search (brief: Chunking).

- Work inside one item at a time, at paragraph boundaries; a paragraph longer than the limit is
  split at sentence boundaries (and, if one sentence is still too long, at word boundaries).
- Aim for about 350 tokens per chunk, never more than 500, counted with the embedding model's
  own tokenizer, label line included. Neighbouring chunks share one paragraph of overlap.
- A chunk under about 60 tokens is merged into its neighbour when the result still fits.
- In Item 1A each risk heading (a short line followed by a longer paragraph) starts a new chunk;
  the heading stays with its paragraphs, is repeated at the top of any continuation chunk, and
  is stored in ``heading``. Chunks never overlap across two risks.
- Every chunk's text starts with a label line, e.g. "Target Corporation 10-K, year ending Feb 1
  2025, Item 1A Risk Factors", so company, year and item shape the embedding too.
- ``content_hash`` = sha256(label + text), which makes re-ingesting idempotent.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from datetime import date

from pydantic import BaseModel

TARGET_TOKENS = 350
MAX_TOKENS = 500
MIN_TOKENS = 60
RISK_HEADING_MAX_WORDS = 40

CountTokens = Callable[[str], int]


class Chunk(BaseModel):
    company: str
    ticker: str
    fiscal_year: int
    accession: str
    item: str
    item_title: str
    position: int  # order within the item
    heading: str | None
    text: str  # starts with the label line
    token_count: int
    content_hash: str


def label(company: str, period_end: date, item: str, item_title: str) -> str:
    """'Target Corporation 10-K, year ending Feb 1 2025, Item 1A Risk Factors'."""
    period = f"{period_end:%b} {period_end.day} {period_end.year}"
    return f"{company} 10-K, year ending {period}, Item {item} {item_title}"


def _split_long(paragraph: str, limit: int, count: CountTokens) -> list[str]:
    """Split a paragraph over ``limit`` tokens at sentence, then word, boundaries."""
    if count(paragraph) <= limit:
        return [paragraph]
    sentences = re.split(r"(?<=[.!?;])\s+", paragraph)
    if len(sentences) == 1:  # one huge sentence: fall back to words
        sentences = paragraph.split(" ")
    pieces, current = [], ""
    for sentence in sentences:
        candidate = f"{current} {sentence}".strip()
        if current and count(candidate) > limit:
            pieces.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        pieces.append(current)
    # A single sentence can still be over the limit; split it by words.
    out = []
    for piece in pieces:
        out.extend(
            _split_long(piece, limit, count) if count(piece) > limit and " " in piece else [piece]
        )
    return out


BULLET_RE = re.compile(r"^\s*[\u2022\u25cf\u25aa\u2013\-*\u00b7]")
TINY_SECTION_WORDS = 40  # a category title or short intro, folded into the next risk


def _is_risk_heading(line: str, next_line: str | None) -> bool:
    words = len(line.split())
    return (
        0 < words <= RISK_HEADING_MAX_WORDS
        and next_line is not None
        and len(next_line.split()) > words
        and not line.endswith((":", ";"))
        and not BULLET_RE.match(line)  # a short bullet before a longer one is not a heading
    )


def _sections(item: str, paragraphs: list[str]) -> list[tuple[str | None, list[str]]]:
    """Item 1A: one section per risk heading. Other items: one section, no heading."""
    if item != "1A":
        return [(None, paragraphs)]
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for i, para in enumerate(paragraphs):
        nxt = paragraphs[i + 1] if i + 1 < len(paragraphs) else None
        if _is_risk_heading(para, nxt):
            sections.append((para, []))
        else:
            sections[-1][1].append(para)
    # Fold a tiny section (a category title such as "STRATEGIC AND COMPETITIVE RISKS", or a short
    # intro) into the next risk as leading context, instead of leaving a near-empty chunk.
    merged: list[tuple[str | None, list[str]]] = []
    carry: list[str] = []  # tiny earlier sections, kept in reading order
    for heading, body in sections:
        if sum(len(p.split()) for p in body) < TINY_SECTION_WORDS:
            carry += [*([heading] if heading else []), *body]
            continue
        merged.append((heading, carry + body))
        carry = []
    if carry:  # a tiny section at the end joins the last risk, or stands alone
        if merged:
            merged[-1][1].extend(carry)
        else:
            merged.append((None, carry))
    return merged


def _pack(paragraphs: list[str], budget: int, count: CountTokens) -> list[list[str]]:
    """Group paragraphs into windows of about TARGET tokens (never over ``budget``) with one
    paragraph of overlap between neighbours."""
    windows: list[list[str]] = []
    current: list[str] = []
    for para in paragraphs:
        if current and count("\n".join([*current, para])) > budget:
            windows.append(current)
            overlap = current[-1]
            # Carry the last paragraph over unless that alone would crowd out new text.
            current = [overlap] if count(f"{overlap}\n{para}") <= budget else []
        current.append(para)
        if count("\n".join(current)) >= TARGET_TOKENS and len(current) > 1:
            windows.append(current)
            current = [current[-1]]
    if current and (not windows or current != windows[-1][-1:]):
        windows.append(current)
    return windows


def _merge_small(windows: list[list[str]], budget: int, count: CountTokens) -> list[list[str]]:
    """Fold windows under MIN_TOKENS into their previous neighbour when the result fits."""
    out: list[list[str]] = []
    for window in windows:
        if out and count("\n".join(window)) < MIN_TOKENS:
            merged = out[-1] + [p for p in window if p not in out[-1][-1:]]
            if count("\n".join(merged)) <= budget:
                out[-1] = merged
                continue
        out.append(window)
    return out


def chunk_item(
    *,
    company: str,
    ticker: str,
    fiscal_year: int,
    period_end: date,
    accession: str,
    item: str,
    item_title: str,
    text: str,
    count: CountTokens,
) -> list[Chunk]:
    head = label(company, period_end, item, item_title)
    chunks: list[Chunk] = []
    for heading, paragraphs in _sections(item, [p for p in text.split("\n") if p.strip()]):
        prefix = [head] + ([heading] if heading else [])
        budget = MAX_TOKENS - count("\n".join(prefix))
        pieces = [piece for p in paragraphs for piece in _split_long(p, budget, count)]
        for window in _merge_small(_pack(pieces, budget, count), budget, count):
            body = "\n".join([*prefix, *window])
            chunks.append(
                Chunk(
                    company=company,
                    ticker=ticker,
                    fiscal_year=fiscal_year,
                    accession=accession,
                    item=item,
                    item_title=item_title,
                    position=len(chunks),
                    heading=heading,
                    text=body,
                    token_count=count(body),
                    content_hash=hashlib.sha256(body.encode()).hexdigest(),
                )
            )
    return chunks
