"""Turn a 10-K HTML filing into clean text and find its standard items (brief: Parsing).

1. HTML to text: drop scripts, styles and hidden elements (inline-XBRL machine data); keep a line
   break only at block elements, so a paragraph split across styling tags stays one line;
   normalise spaces, quotes and dashes; skip financial tables (over 30% digits) and join other
   table rows as ``cell | cell``; drop page-number lines and running headers/footers.
2. Item detection: every short line that starts with "Item <n>" is a candidate heading (a
   heading split across lines, "Item 1A." then "Risk Factors", is joined). A candidate's span runs
   to the next candidate for a different item, and each item takes the candidate with the
   longest span, so table-of-contents entries lose to the real headings.
3. Validation: Items 1, 1A and 7 need at least 500 words, otherwise the filing is marked
   ``needs_attention``. Manual fixes live in ``config/item_overrides.yaml``.
"""

from __future__ import annotations

import re
import warnings
from collections import Counter
from pathlib import Path

import yaml
from bs4 import BeautifulSoup, NavigableString, XMLParsedAsHTMLWarning
from pydantic import BaseModel

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

# Items indexed in v1 (brief: "Which items to index"); Item 8 and the rest are not.
INDEXED_ITEMS = {
    "1": "Business",
    "1A": "Risk Factors",
    "1C": "Cybersecurity",
    "3": "Legal Proceedings",
    "7": "Management's Discussion and Analysis",
    "7A": "Quantitative and Qualitative Disclosures About Market Risk",
}
REQUIRED_ITEMS = ("1", "1A", "7")
MIN_WORDS = 500
OVERRIDES_PATH = Path(__file__).resolve().parents[2] / "config" / "item_overrides.yaml"

BLOCK_TAGS = [
    "p", "div", "br", "tr", "li", "ul", "ol", "table",
    "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "center",
]  # fmt: skip
FINANCIAL_TABLE_DIGIT_SHARE = 0.30
REPEATED_LINE_MIN = 5  # a short line seen this often is a running header or footer
HEADING_MAX_CHARS = 120

_ITEM_RE = re.compile(
    r"^(?:part\s+[ivx]+\s*[,.:\-]?\s*)?item\s*(\d{1,2}[a-c]?)\s*(?:[.:\-]\s*|\s+|$)(.*)$",
    re.IGNORECASE,
)
_BARE_ITEM_RE = re.compile(r"^item$", re.IGNORECASE)
_BARE_NUMBER_RE = re.compile(r"^(\d{1,2}[a-c]?)\s*[.:\-]?$", re.IGNORECASE)
_PAGE_NUMBER_RE = re.compile(r"^(?:page\s+)?(?:\d{1,3}|[ivxlc]{1,6})$", re.IGNORECASE)
# Words that show "Item 7" is being referred to, not introduced: "Item 7 of this report".
_CROSS_REFERENCE_RE = re.compile(
    r"\b(of|in)\s+(this|our|the)\b|\bincorporated\b|\bsee\b|\brefer", re.IGNORECASE
)


class ItemText(BaseModel):
    item: str
    title: str
    text: str
    words: int
    source: str = "auto"  # auto | override


class ParsedFiling(BaseModel):
    ticker: str
    accession: str
    fiscal_year: int
    items: dict[str, ItemText]
    warnings: list[str]
    needs_attention: bool


# --- 1. HTML to text ----------------------------------------------------------------------


def _normalise(text: str) -> str:
    text = text.replace("\xa0", " ").replace("​", "")
    text = re.sub(r"[‘’‛′]", "'", text)
    text = re.sub(r"[“”‟″]", '"', text)
    text = re.sub(r"[‐-―−]", "-", text)
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def _table_text(table) -> str | None:
    """A text table as ``cell | cell`` rows, or None for a financial table (mostly digits)."""
    rows = []
    for tr in table.find_all("tr"):
        cells = [_normalise(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
        cells = [c for c in cells if c and c not in {"$", "%", ")", "("}]
        if cells:
            rows.append(" | ".join(cells))
    flat = "".join(rows)
    if not flat:
        return ""
    digits = sum(ch.isdigit() for ch in flat)
    if digits / len(flat.replace(" ", "")) > FINANCIAL_TABLE_DIGIT_SHARE:
        return None
    return "\n".join(rows)


def html_to_lines(html: str, warnings_out: list[str] | None = None) -> list[str]:
    """Clean text lines (one per paragraph, heading or table row) from a filing's HTML."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    for tag in soup.select('[style*="display:none"], [style*="display: none"]'):
        if tag.decomposed:
            continue
        words = len(tag.get_text(" ").split())
        if words > 50 and warnings_out is not None and not tag.find(re.compile(r"^ix:", re.I)):
            # The XBRL header holds ix: elements; hidden prose anywhere else is suspicious.
            warnings_out.append(f"removed a hidden <{tag.name}> holding {words} words")
        tag.decompose()
    for table in soup.find_all("table"):
        text = _table_text(table)
        table.replace_with(NavigableString(f"\n{text}\n" if text else "\n"))
    for br in soup.find_all("br"):
        br.replace_with(NavigableString("\n"))
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_before(NavigableString("\n"))
        tag.insert_after(NavigableString("\n"))
    lines = [_normalise(line) for line in soup.get_text("").split("\n")]
    lines = [line for line in lines if line]
    return _drop_page_furniture(lines)


def _drop_page_furniture(lines: list[str]) -> list[str]:
    """Remove page-number lines and short lines that repeat through the document."""

    def shape(line: str) -> str:  # "Apple Inc. | 2025 Form 10-K | 12" -> digits ignored
        return re.sub(r"\d+", "#", line.lower())

    def furniture_candidate(line: str) -> bool:
        # Running headers are short and never read like a sentence; a short real sentence that
        # happens to recur must survive.
        sentence = len(line.split()) >= 5 and line.endswith((".", "!", "?"))
        return len(line) < 80 and not sentence and not _ITEM_RE.match(line)

    counts = Counter(shape(line) for line in lines if furniture_candidate(line))
    return [
        line
        for line in lines
        if not _PAGE_NUMBER_RE.match(line)
        and not (furniture_candidate(line) and counts[shape(line)] >= REPEATED_LINE_MIN)
    ]


# --- 2. Item detection --------------------------------------------------------------------


def _join_split_headings(lines: list[str]) -> list[str]:
    """Join headings split across lines: "Item" / "1A." / "Risk Factors" or "Item 1A." /
    "Risk Factors" become one heading line."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if _BARE_ITEM_RE.match(line) and i + 1 < len(lines) and _BARE_NUMBER_RE.match(lines[i + 1]):
            line = f"Item {lines[i + 1]}"
            i += 1
        m = _ITEM_RE.match(line)
        if m and not m.group(2).strip() and i + 1 < len(lines):
            nxt = lines[i + 1]
            if len(nxt) < HEADING_MAX_CHARS and not _ITEM_RE.match(nxt):
                line = f"{line.rstrip()} {nxt}"
                i += 1
        out.append(line)
        i += 1
    return out


def find_candidates(lines: list[str]) -> list[tuple[int, str, str]]:
    """(line index, item number, title) for every line that looks like an item heading."""
    found = []
    for idx, line in enumerate(lines):
        if len(line) > HEADING_MAX_CHARS:
            continue
        m = _ITEM_RE.match(line)
        if not m:
            continue
        title = m.group(2).strip(" .:-|")
        if _CROSS_REFERENCE_RE.search(title):
            continue  # "Item 7 of this Form 10-K" refers to the item; it does not start it
        found.append((idx, m.group(1).upper(), title))
    return found


def _words(lines: list[str]) -> int:
    return sum(len(line.split()) for line in lines)


def detect_items(lines: list[str]) -> dict[str, tuple[int, int, str]]:
    """For each item, (start, end, title) of the candidate with the longest span in words."""
    cands = find_candidates(lines)
    best: dict[str, tuple[int, int, str, int]] = {}
    for k, (start, item, title) in enumerate(cands):
        end = len(lines)
        for later_start, later_item, _ in cands[k + 1 :]:
            if later_item != item:
                end = later_start
                break
        size = _words(lines[start + 1 : end])
        if item not in best or size > best[item][3]:
            best[item] = (start, end, title, size)
    return {item: (s, e, t) for item, (s, e, t, _) in best.items()}


# --- 3. Overrides, validation, output -----------------------------------------------------


def _strip_repeated_heading(line: str, item: str, title: str) -> str | None:
    """Inside an item, a line repeating that item's own heading is page furniture (Ford prints
    "Item 1A. Risk Factors (Continued)" on every page; Microsoft's footers are a bare "Item 1A").
    Return None to drop it, or what is left once the "Item N" prefix is removed (Microsoft's
    footer can be joined to a real subheading: "Item 1 LinkedIn" keeps "LinkedIn")."""
    m = _ITEM_RE.match(line)
    if not m or m.group(1).upper() != item:
        return line
    rest = re.sub(r"\(continued\)", "", m.group(2), flags=re.IGNORECASE).strip(" .:-|")
    if not rest:
        return None
    rest_l, title_l = rest.lower().replace("\u2019", "'"), title.lower()
    return None if title_l.startswith(rest_l) or rest_l.startswith(title_l) else rest


def load_overrides(path: Path = OVERRIDES_PATH) -> dict[str, dict[str, dict[str, str]]]:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _override_span(lines: list[str], rule: dict[str, str]) -> tuple[int, int] | None:
    start_re, end_re = re.compile(rule["start_regex"]), re.compile(rule["end_regex"])
    starts = [i for i, line in enumerate(lines) if start_re.search(line)]
    for s in reversed(starts):  # the last match is past the table of contents
        for e in range(s + 1, len(lines)):
            if end_re.search(lines[e]):
                return s, e
    return None


def parse_filing(
    html: str,
    *,
    ticker: str,
    accession: str,
    fiscal_year: int,
    overrides: dict | None = None,
) -> ParsedFiling:
    notes: list[str] = []
    lines = _join_split_headings(html_to_lines(html, notes))
    spans = detect_items(lines)
    items: dict[str, ItemText] = {}
    for item, title in INDEXED_ITEMS.items():
        rule = (overrides or {}).get(accession, {}).get(item)
        if rule:
            span = _override_span(lines, rule)
            if span is None:
                notes.append(f"Item {item}: override did not match")
                continue
            start, end, source = span[0], span[1], "override"
        elif item in spans:
            start, end, _ = spans[item]
            source = "auto"
        else:
            continue
        body = [
            kept
            for line in lines[start + 1 : end]
            if (kept := _strip_repeated_heading(line, item, title)) is not None
        ]
        text = "\n".join(body)
        if "incorporated herein by reference" in text.lower() and _words(body) < MIN_WORDS:
            notes.append(f"Item {item}: incorporated by reference from another document")
        # The standard title, not the heading as printed: some filings put other text there
        # (Microsoft's "Item 1" line is followed by its forward-looking-statements note).
        items[item] = ItemText(item=item, title=title, text=text, words=_words(body), source=source)
    for item in REQUIRED_ITEMS:
        if item not in items:
            notes.append(f"Item {item}: missing")
        elif items[item].words < MIN_WORDS:
            notes.append(f"Item {item}: only {items[item].words} words")
    needs = any(item not in items or items[item].words < MIN_WORDS for item in REQUIRED_ITEMS)
    return ParsedFiling(
        ticker=ticker,
        accession=accession,
        fiscal_year=fiscal_year,
        items=items,
        warnings=notes,
        needs_attention=needs,
    )
