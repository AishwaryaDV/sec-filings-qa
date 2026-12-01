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
make ingest    # download, parse, chunk and embed the filings (needs SEC_USER_AGENT in .env)
make item-report  # items found per filing, with word counts (docs/item-report.md)
make probe     # top 5 search results for ten test questions (docs/retrieval-probe.md)
make questions # rebuild and check the 60 eval questions; refresh docs/eval-review.md
make eval-retrieval  # retrieval metrics on the verified tune questions (no model needed)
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

## Search index

Each item is cut into chunks of about 350 tokens (never more than 500, counted with the embedding
model's own tokenizer) at paragraph boundaries, with one paragraph of overlap between neighbours.
In Risk Factors every risk heading starts a new chunk and stays at the top of it. Every chunk
begins with a label line such as `Target Corporation 10-K, year ending Feb 1 2025, Item 1A Risk
Factors`, so the company, year and section shape the search too.

Chunks are embedded locally with [BAAI/bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5)
(384 dimensions, through fastembed on the CPU; no paid service) and stored in Postgres with
pgvector, alongside a full-text index. Search combines the two: the 20 nearest chunks by meaning
and the 20 best keyword matches, merged with reciprocal rank fusion. Questions get the model
card's query prefix; passages do not.

The index holds 2,900 chunks from the 20 filings (mean 378 tokens, max 498). Re-running ingest
adds nothing; if the parser or chunker changes, only the affected chunks are re-embedded and the
old ones removed. [`docs/retrieval-probe.md`](docs/retrieval-probe.md) shows the top 5 results for
ten test questions (`make probe`).

## Eval questions

[`eval/questions.yaml`](eval/questions.yaml) holds 60 questions: 25 about one company, 15
comparisons, 10 asking for a figure, and 10 that must be refused (a company or year that is not
indexed, a forecast, investment advice, off topic). 40 are for tuning and 20 are held back,
split once with a fixed seed.

Every answerable question carries the exact quote from the filing that answers it. A script
checks that each quote really is in the parsed filing, each expected number is in its quote, and
each expected phrase is in its evidence; the owner then confirms each question against the real
filing ([`docs/eval-review.md`](docs/eval-review.md)). Only verified questions count in any
reported metric.

Retrieval is scored without a model (`make eval-retrieval`): Hit@5 (a chunk from the right
company, year and section in the top 5), MRR, right-filing rate, and comparison balance (both
companies present in a comparison's evidence).

First baseline, M4 plain search on the 34 verified tune questions: Hit@5 0.88, MRR 0.63,
right-filing rate 0.48, comparison balance 0.70 ([`eval/retrieval_baseline.json`](eval/retrieval_baseline.json)).
The low right-filing rate is the gap M6's filters and per-company search are built to close.

## Licence

MIT. See [`LICENSE`](LICENSE).
