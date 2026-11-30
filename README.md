# sec-filings-qa

Ask questions about the annual reports (Form 10-K) of 10 well-known US companies and get short
answers that cite the company, fiscal year and report section, with a link to the filing on
sec.gov. Compare two companies side by side, and get a clear refusal when the filings cannot
support an answer.

> Work in progress. The build follows the milestones in `docs/PROJECT_B_BRIEF.txt`; choices the
> brief leaves open are in [`DECISIONS.md`](DECISIONS.md), and what is reused from
> [safe-db-mcp](https://github.com/AishwaryaDV/safe-db-mcp) is in
> [`docs/from-project-a.md`](docs/from-project-a.md).

## Quick start

```bash
make setup     # virtualenv + install (Python 3.11+; if python3 is older: make setup PYTHON=python3.11)
make db-up     # Postgres with pgvector in Docker, on port 5440
make ingest    # download and parse the filings (needs SEC_USER_AGENT in .env)
make item-report  # items found per filing, with word counts (docs/item-report.md)
make test      # test suite
make lint      # ruff lint + format check
```

## Data

The two most recent annual reports (Form 10-K) of 10 companies, 20 filings, downloaded from the
SEC's public EDGAR system (`data.sec.gov` submissions data and `www.sec.gov/Archives`):

| Pair | Companies |
| --- | --- |
| Tech | Apple (AAPL), Microsoft (MSFT) |
| Beverages | Coca-Cola (KO), PepsiCo (PEP) |
| Retail | Walmart (WMT), Target (TGT) |
| Autos | Ford (F), General Motors (GM) |
| Apparel | Nike (NKE), Under Armour (UAA) |

Downloads follow the SEC's [access rules](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data):
every request names a person and email (`SEC_USER_AGENT`), requests stay at 5 per second (half
the SEC's limit), busy responses are retried with backoff, and every file is saved under
`data/raw/` (not committed) so a re-run makes no requests. Only plain `10-K` forms are used;
amendments (`10-K/A`) and transition reports (`10-KT`) are skipped.

**Fiscal years** are labelled by the calendar year the period ends in, so Walmart's and Target's
years ending in late January 2026 are "FY2026". The full period-end date is always shown next to
it.

## Parsing

Each filing's HTML becomes clean text, and six standard items are found in it: 1 Business, 1A Risk
Factors, 1C Cybersecurity, 3 Legal Proceedings, 7 Management's Discussion and Analysis, 7A Market
Risk. Item 8 (financial statements) is not indexed.

- Hidden inline-XBRL data, scripts and styles are removed; financial tables (mostly digits) are
  skipped and text tables kept as `cell | cell` rows; page numbers and running headers go.
- Every short line starting "Item <n>" is a candidate heading. Each candidate's span runs to the
  next different item, and each item takes its longest span, so table-of-contents entries and
  cross-references lose to the real headings.
- Business, Risk Factors and MD&A must each have at least 500 words. Spans the rule gets wrong are
  fixed in [`config/item_overrides.yaml`](config/item_overrides.yaml), each with its reason.

The result for all 20 filings is in [`docs/item-report.md`](docs/item-report.md) (`make
item-report`). Every filing passes; one company needed an override (PepsiCo, whose financial
statements sit inside Item 7).

## Licence

MIT. See [`LICENSE`](LICENSE).
