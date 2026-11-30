"""Choose each company's latest annual reports from SEC submissions data, and download them.

Rules from the brief (EDGAR download and filings table):
- keep rows whose form is exactly "10-K" (amendments "10-K/A" and transition reports "10-KT"
  are skipped), sort by report date, newest first, and take the first two;
- the document URL is built from the CIK (no leading zeros), the accession number (dashes
  removed) and the primary document name;
- ``fiscal_year`` is the year of the period-end date (the brief's simplification: a year ending
  in late January is labelled by that calendar year; the UI always shows the full date).
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from secqa.companies import Company
from secqa.edgar import EdgarClient

ANNUAL_FORM = "10-K"
REPORTS_PER_COMPANY = 2


class FilingRef(BaseModel):
    """One annual report chosen from the submissions data."""

    company: str
    ticker: str
    cik: str
    form: str
    accession: str
    period_end: date
    filed_on: date
    primary_document: str

    @property
    def fiscal_year(self) -> int:
        return self.period_end.year

    @property
    def url(self) -> str:
        return document_url(self.cik, self.accession, self.primary_document)


class Filing(FilingRef):
    """A downloaded annual report: the row written to the filings table."""

    raw_path: str
    sha256: str


def submissions_url(cik: str) -> str:
    return f"https://data.sec.gov/submissions/CIK{cik}.json"


def document_url(cik: str, accession: str, primary_document: str) -> str:
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
        f"{accession.replace('-', '')}/{primary_document}"
    )


def select_annual_reports(
    submissions: dict, company: Company, n: int = REPORTS_PER_COMPANY
) -> list[FilingRef]:
    """The ``n`` newest plain 10-K filings in ``submissions['filings']['recent']``."""
    recent = submissions["filings"]["recent"]
    rows = [
        FilingRef(
            company=company.name,
            ticker=company.ticker,
            cik=company.cik,
            form=recent["form"][i],
            accession=recent["accessionNumber"][i],
            period_end=date.fromisoformat(recent["reportDate"][i]),
            filed_on=date.fromisoformat(recent["filingDate"][i]),
            primary_document=recent["primaryDocument"][i],
        )
        for i in range(len(recent["form"]))
        if recent["form"][i] == ANNUAL_FORM
    ]
    rows.sort(key=lambda r: (r.period_end, r.filed_on), reverse=True)
    if len(rows) < n:
        # Older filings live in the paged files[] JSONs; none of the 10 companies needs them.
        raise ValueError(f"{company.ticker}: only {len(rows)} 10-K(s) in the recent filings")
    return rows[:n]


def download(
    company: Company, client: EdgarClient, raw_dir: Path, *, force: bool = False
) -> list[Filing]:
    """Fetch the submissions JSON and the latest annual reports into ``raw_dir/<ticker>/``."""
    import json

    folder = raw_dir / company.ticker
    submissions = json.loads(
        client.fetch(submissions_url(company.cik), folder / "submissions.json", force=force)
    )
    filings = []
    for ref in select_annual_reports(submissions, company):
        dest = folder / f"{ref.accession}.htm"
        body = client.fetch(ref.url, dest, force=force)
        filings.append(
            Filing(**ref.model_dump(), raw_path=str(dest), sha256=hashlib.sha256(body).hexdigest())
        )
    return filings
