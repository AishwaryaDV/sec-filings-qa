# sec-filings-qa

Ask questions about the annual reports (Form 10-K) of 10 well-known US companies and get short
answers that cite the company, fiscal year and report section, with a link to the filing on
sec.gov. Compare two companies side by side, and get a clear refusal when the filings cannot
support an answer.

> **Live demo:** _link added at deploy_ · Deploying: [`deploy/HANDOVER.md`](deploy/HANDOVER.md)

![A comparison of Ford and GM on tariffs: what the app understood, a table with a cited cell per
company, the calculator's working, the source panel open on the cited passage, then a refused
investment question](docs/demo.gif)

## Results at a glance

Measured on 60 questions written from the filings and each checked by hand against them: 40 for
tuning and 20 held back and run once at the end. Scored by code, not by a model.

| | Tune (40) | Held back (20, run once) |
|---|---|---|
| Answer correctness | **0.91** (0.91 in all three recordings) | **0.75** |
| Exact figures in numeric answers | 1.00 | 1.00 |
| Refused, or answered, as it should be | 0.95 | 0.95 |
| Search: the answering passage retrieved | 0.94 | 0.94 |
| Search: passages from the right company and year | 1.00 | 1.00 |

The gap between tune and held back is in comparisons (2 of 5 held back), written up in
[failure 7](docs/failures.md). The same questions through a standard LangChain chain score 0.79 on
tune and 0.75 held back, with 0.51 and 0.50 of its passages from the right company and year
([comparison](#hand-built-vs-langchain)).

## How it works

```mermaid
flowchart LR
    Q[Question] --> U["Understand (plain code)<br/>companies, years, sections,<br/>refusals"]
    U -- refused in code --> R[Refusal card]
    U --> S["Search Postgres + pgvector<br/>per company and year:<br/>meaning + keywords (RRF)"]
    S --> M["One model call<br/>evidence E1..En, JSON schema,<br/>calculate tool"]
    M --> V{"Validate in code<br/>schema, citations,<br/>every figure"}
    V -- fails twice --> N["'Not in the filings'"]
    V -- passes --> A["Cited answer or<br/>comparison table"]
    subgraph offline ["Offline, on the owner's machine"]
      E["SEC EDGAR<br/>20 10-K filings"] --> P[Parse items] --> C["Chunk + embed<br/>2,900 passages"]
    end
    C --> S
```

Choices the brief left open are in [`DECISIONS.md`](DECISIONS.md); what is reused from
[safe-db-mcp](https://github.com/AishwaryaDV/safe-db-mcp) is in
[`docs/from-project-a.md`](docs/from-project-a.md).

## Quick start

```bash
make setup     # virtualenv + install (Python 3.11+; if python3 is older: make setup PYTHON=python3.11)
make db-up     # Postgres with pgvector in Docker, on port 5440
make ingest    # download, parse, chunk and embed the filings (needs SEC_USER_AGENT in .env)
make item-report  # items found per filing, with word counts (docs/item-report.md)
make probe     # top 5 search results for ten test questions (docs/retrieval-probe.md)
make questions # rebuild and check the 60 eval questions; refresh docs/eval-review.md
make eval-retrieval  # retrieval metrics on the verified tune questions (no model needed)
make eval-answers    # answer metrics, replayed from the recorded answers (no model needed)
make demo      # the API, replaying recorded answers (no key needed); then in another shell:
make web       # the site on http://localhost:3000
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
company, year and section in the top 5), MRR, right-filing rate, comparison balance (both
companies present in a comparison's evidence) and comparison evenness (how evenly the evidence is
split between the compared companies). The same run scores question understanding: whether each
question gets the refusal it should (or none) and the right companies and filings.

## Understanding and search

Before any model call, plain code reads the question ([`src/secqa/understand.py`](src/secqa/understand.py)):

- **Companies.** Names, aliases and tickers. Names that are ordinary words (Apple, Target, Ford)
  count only when capitalised or next to a cue such as "stock", "10-K" or a possessive, so "the
  target market for Nike shoes" means Nike only.
- **Years.** "fiscal 2024" picks that filing; "latest" or no year the newest; "last year" the one
  before; "both years" both. A year in a name ("the 2025 restructuring plan") is not a period.
- **Sections.** Words such as "risk", "lawsuit" or "revenue" point at Items 1A, 3 or 7.
- **Refusals.** Investment advice, forecasts, a company or year that is not indexed (listing what
  is), and off-topic questions are refused here, with no model call.

The result is shown as one line, for example *Companies: Ford, General Motors · Period: Ford
year ending Dec 31 2025; General Motors year ending Dec 31 2025 · Sections: any · Mode:
comparison*. Then [`src/secqa/retrieve.py`](src/secqa/retrieve.py) searches each company's filing
separately, limited to the hinted sections (widened if that finds too little), and keeps the
evidence within 3,000 tokens.

Results on the verified questions ([`docs/retrieval-results.md`](docs/retrieval-results.md),
generated from the saved runs):

| Setup (tune split, 34 questions) | Hit@5 | Passage hit | MRR | Right filing | Compare balance |
|---|---|---|---|---|---|
| M4 plain search, no understanding | 0.88 | 0.79 | 0.62 | 0.46 | 0.70 |
| Experiment 1: filters off | 0.94 | 0.79 | 0.63 | 0.42 | 0.90 |
| Experiment 2: one combined search | 1.00 | 0.94 | 0.94 | 1.00 | 1.00 |
| Glossary off | 1.00 | 0.91 | 0.93 | 1.00 | 1.00 |
| **Shipped: filters, per-company search, glossary** | **1.00** | **0.94** | **0.94** | **1.00** | **1.00** |

*Passage hit* is the strictest measure: the passage that answers the question is in the evidence,
not just its section. A small [glossary](config/glossary.yaml) adds the filing's words for
everyday ones ("shoplifting" also searches "theft" and "shrink"). A cross-encoder reranker was
tried too: it ranked the right passage higher (MRR 0.98) but found nothing more, at 8 seconds a
question on this hardware, so it ships switched off.

On the 16 held-back questions, run once with the shipped settings: Hit@5 0.94, passage hit 0.94,
right filing 1.00, compare balance 1.00; in the M6 experiments the combined search lost a company
in one held-back comparison (balance 0.80). Understanding got every refusal, company and filing
right on all 60 questions.

The filters are the big win: right filing goes from about half to all, and the right section
ranks first far more often (MRR 0.62 to 0.94). Per-company search matters for comparisons: with
one combined search the busier company crowds out the other.

CI runs these metrics on every push against a small fixture index
([`eval/ci_fixture.py`](eval/ci_fixture.py): the 1,224 chunks the tune searches actually consider,
which reproduces the full-index numbers exactly) and fails if Hit@5 drops more than 3 points
below [`eval/retrieval_baseline.json`](eval/retrieval_baseline.json).

## Answers

[`src/secqa/answer.py`](src/secqa/answer.py) makes one model call with the evidence numbered
[E1], [E2]... and the rules in [`prompts/answer.md`](prompts/answer.md) (versioned; its hash is
stored with every eval run). The model returns JSON: a cited answer, or for a comparison a table
with one column per company. For arithmetic it must call `calculate` ([`src/secqa/calc.py`](src/secqa/calc.py):
percentage change, ratio, difference, in decimal arithmetic, refusing a zero denominator), and the
answer shows the formula.

Nothing the model writes is trusted until code has checked it:

1. The JSON matches the schema.
2. Every cited evidence number is one that was retrieved (code maps them to chunk ids).
3. An answer has a citation; every comparison cell has one, from its own company.
4. **Number check:** every figure in a sentence appears in a chunk that sentence cites, or is a
   calculator result ([`src/secqa/numbers.py`](src/secqa/numbers.py) normalises "$1.9 billion",
   "$1,900 million" and a table's bare "1,900" in millions to the same value).

On a failure the model gets one retry with the errors; a second failure becomes a "not in the
filings" refusal. Refusal sentences are written in code, never by the model.

Answer results ([`docs/answer-results.md`](docs/answer-results.md); the tune answers are
replayed from the committed cache, so CI re-scores them on every push with no model call):

| Metric | Tune (40) | Held back (20, run once) |
|---|---|---|
| Answer correctness | 0.91 | 0.75 |
| Numeric exact match | 1.00 | 1.00 |
| Refusal accuracy | 0.95 | 0.95 |
| Answers that needed the retry for a figure | 0.03 | 0.06 |

The tune answers were recorded three times as separate model calls: correctness was 0.91 each
time and 38 of 40 questions scored the same in all three
([`docs/answer-variance.md`](docs/answer-variance.md)). The misses are mostly retrieval: the right
section without the paragraph that answers it, so the model says the answer is not there rather
than guess. Eval answers were recorded with the owner's Claude login (`claude_sdk`, testing only);
production uses `anthropic_api`, checked with one live question per project before handover.

## Website and API

The site ([`web/`](web/), Next.js, light and dark themes, usable at 360 px) has company chips
(choosing two switches to a comparison), a period filter (latest, previous, both, or one fiscal
year, labelled with period end dates), example questions, and the answer: what was understood,
then a cited answer or a comparison table, the calculator's working, or a refusal card that looks
different from an error. Every citation chip opens a source panel with the passage, the company,
period and section, and a link to the filing on sec.gov; it works with the keyboard and closes
with Escape. A read-only `/eval` page shows the current eval numbers. Screenshots are in
[`docs/screenshots/`](docs/screenshots/).

The API ([`src/secqa/api.py`](src/secqa/api.py)) streams each answer as server-sent events:
`understanding` as soon as the question is read, `evidence` once search is done, then `final`.
Questions refused in code and repeats of a stored answer are free and do not count. Anything that
needs the model counts against a daily cap per visitor (20, by hashed IP, no cookies) and a
global cap below the model budget; over a cap is an HTTP 429 that points at the examples.
Answers and thumbs-up/down feedback are stored for review.

## Hand-built vs LangChain

As an experiment, the same Q&A was also built the standard LangChain way
([`experiments/lc_compare/`](experiments/lc_compare/)): a PGVector store holding the same
passages and embeddings, LangChain's BM25 + vector ensemble retriever, a prompt chain, and the same
model through the same client. It has none of the question understanding, filters, per-company
search or checks. It never serves users.

| | Hand-built, tune | LangChain, tune | Hand-built, held back | LangChain, held back |
|---|---|---|---|---|
| Answer correctness | **0.91** | 0.79 | 0.75 | 0.75 |
| Exact figures | **1.00** | 0.86 | **1.00** | 0.67 |
| Refused, or answered, as it should be | **0.95** | 0.88 | 0.95 | 0.95 |
| Passages from the right company and year | **1.00** | 0.51 | **1.00** | 0.50 |
| Answering passage retrieved | **0.94** | 0.82 | **0.94** | 0.81 |
| Tokens per answer | 9,877 | **5,101** | 9,138 | **5,211** |

The hand-built version's gains come from reading the question first: half of LangChain's passages
are from the wrong company or year, which costs it the figures. LangChain is cheaper per answer
because it sends less evidence and checks nothing. Its refusals often decline and then answer
anyway; they are counted as refusals when the first sentence declines. Full tables:
[`docs/langchain-comparison.md`](docs/langchain-comparison.md).

## MCP server

`secqa-mcp` exposes the same search to Claude Desktop, Cursor or any MCP client over stdio, with
three read-only tools: `list_companies`, `search_filings` (query, optional company, year, item,
k up to 10) and `get_section` (one item of one filing, in order). No model call happens inside it;
every passage comes back with its sec.gov link, and an unknown company, year or item is an error
listing the valid values.

Claude Desktop (`claude_desktop_config.json`) or Cursor (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "sec-filings-qa": {
      "command": "/path/to/sec-filings-qa/.venv/bin/secqa-mcp",
      "env": { "DATABASE_URL": "postgresql://secqa:secqa@localhost:5440/secqa" }
    }
  }
}
```

It needs the database from `make db-up` and `make ingest`. Five questions asked through a real
client (Claude Code) are in [`docs/CLIENT_TEST.md`](docs/CLIENT_TEST.md): all five correct, with
links, including a refusal for a company that is not indexed.

## Failures, written up

Seven are in [`docs/failures.md`](docs/failures.md), each with what happened, why and what changed.
Five that shaped the system:

1. **Right section, wrong paragraph.** "Is shoplifting a risk for Target?" found Target's risk
   factors but not the passage on "shrink" and "theft"; the model correctly said the answer was
   not there. The glossary fixed this one; "what company did Walmart buy" is still open.
2. **The number check refused correct answers.** It read "December 31" as the figure 31 and did
   not know a table's bare "4,235" was in millions. Fixing that moved numeric accuracy from 0.43
   to 1.00 on the same model replies.
3. **It would have accepted a figure 1,000 times too large.** The fix for (2) let a bare figure
   stand for thousands, millions or billions; a review caught it, and a bare figure now takes only
   its table's unit.
4. **Replays failed on GitHub's machines.** The embedding model's last digits differ between ARM
   and x86, two near-tied passages swapped, and the replayed prompt no longer matched. The eval now
   uses saved query vectors.
5. **Held-back comparisons: 2 of 5.** One company of a pair got the wrong passage, or the answer
   left out the key figure. Reported as measured, not tuned on the held-back questions.

## Running it locally, free

`make demo` starts the API replaying the recorded answers, and `make web` the site, so the tune
questions and the examples work with no API key and no model call. To answer new questions, set
`LLM_BACKEND=anthropic_api` and `ANTHROPIC_API_KEY` in `.env` (or a Gemini key with
`LLM_BACKEND=gemini`).

## Costs, limits and deployment

- **Model cost:** one answer is one or two calls to Claude Sonnet 5 at about 9,000 input tokens
  (the evidence) and a few hundred out, about $0.02 to $0.04. A live comparison measured before
  handover cost $0.038.
- **Limits:** 20 questions per visitor per day (by hashed IP) and 150 in total, below the daily
  model budget of 200 calls. Code refusals and repeated questions are free and do not count.
  Questions are limited to 500 characters. The load test is in
  [`docs/load-test.md`](docs/load-test.md).
- **Everything else is free:** embeddings run locally on the CPU, and the data is a 31 MB Postgres
  database.
- **Deployment:** self-hosted on Ubuntu behind nginx, with systemd services and Postgres with
  pgvector on the same server ([`deploy/README.md`](deploy/README.md),
  [`deploy/HANDOVER.md`](deploy/HANDOVER.md)).

## Privacy

No accounts and no cookies. The daily cap stores a short keyed hash of the visitor's IP address
(HMAC with a server secret, so it cannot be reversed by hashing every address), never the address,
and keeps it for two days. Questions, answers and optional thumbs-up/down feedback
are stored to review quality. Nothing is sent anywhere except the question and its evidence to the
model provider.

## Not financial advice

The answers summarise what companies wrote in their public SEC filings. They are not investment
advice, and the app refuses to give any, or to predict results. Always read the filing itself:
every answer links to it.

## Licence

MIT. See [`LICENSE`](LICENSE).
