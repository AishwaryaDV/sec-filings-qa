"""Find the numbers in a text and normalise them, for the number check (brief: Validation 4).

``extract_numbers`` finds dollar amounts, percentages and plain numbers, including scale words
("$1.9 billion", "306,000", "2.6 percent", "41%"), and turns each into a decimal value in base
units ("$1.9 billion" -> 1900000000). It skips what is not a figure: four-digit years, citation
markers such as [1] or [E2], list numbers at the start of a line, and digits inside a word or code
("10-K", "GLP-1", "Item 1A", "Q4", "E1").

Two numbers match when their values are equal ignoring sign (filings print losses as "(5,076)"
or "negative 131.8%"), so "$1,900 million" matches "$1.9 billion".
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from pydantic import BaseModel

SCALES = {
    "thousand": Decimal(10) ** 3,
    "k": Decimal(10) ** 3,
    "million": Decimal(10) ** 6,
    "mn": Decimal(10) ** 6,
    "m": Decimal(10) ** 6,
    "billion": Decimal(10) ** 9,
    "bn": Decimal(10) ** 9,
    "b": Decimal(10) ** 9,
    "trillion": Decimal(10) ** 12,
}

NUMBER = re.compile(
    r"""
    (?P<dollar>\$\s?)?
    (?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)
    (?:\s?(?P<pct>%|percent\b|per\ cent\b|percentage\ points?\b))?
    (?:\s?(?P<scale>thousand|million|billion|trillion|mn|bn)\b|(?P<abbr>[kKmMbB])\b)?
    """,
    re.VERBOSE | re.IGNORECASE,
)
CITATION = re.compile(r"\[(?:E)?\d+(?:\s*,\s*(?:E)?\d+)*\]")
LIST_NUMBER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)


class Mention(BaseModel):
    raw: str
    value: Decimal
    percent: bool
    start: int


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = CITATION.sub(lambda m: " " * len(m.group(0)), text)
    return LIST_NUMBER.sub(lambda m: " " * len(m.group(0)), text)


def extract_numbers(text: str) -> list[Mention]:
    clean = _clean(text)
    found = []
    for m in NUMBER.finditer(clean):
        before = clean[m.start() - 1] if m.start() else " "
        after = clean[m.end()] if m.end() < len(clean) else " "
        if before.isalpha() or before in "-_/" or after.isalpha() or after == "-":
            continue  # part of a word or code: 10-K, GLP-1, Q4, E1, 1A
        if m.group("abbr") and m.group("abbr").lower() != "k" and not m.group("dollar"):
            continue  # "1B", "7A": an item number, not a billion
        num = Decimal(m.group("num").replace(",", ""))
        has_unit = m.group("dollar") or m.group("pct") or m.group("scale") or m.group("abbr")
        if not has_unit and re.fullmatch(r"(19|20)\d{2}", m.group("num")):
            continue  # a year
        scale = (m.group("scale") or m.group("abbr") or "").lower()
        value = num * SCALES.get(scale, Decimal(1))
        found.append(
            Mention(
                raw=m.group(0).strip(),
                value=value,
                percent=bool(m.group("pct")),
                start=m.start(),
            )
        )
    return found


def same_number(a: Decimal, b: Decimal) -> bool:
    return abs(a) == abs(b)


def rounds_to(answer: Decimal, exact: Decimal) -> bool:
    """True when ``answer`` is ``exact`` rounded to the answer's own decimal places."""
    places = max(-int(answer.as_tuple().exponent), 0)
    return abs(exact).quantize(Decimal(1).scaleb(-places)) == abs(answer)


def normalise_text(text: str) -> str:
    """Lower case, accents removed, "percent" as "%": for matching expected phrases."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r"\s?(percent|per cent)\b", "%", text)
    return re.sub(r"\s+", " ", text)
