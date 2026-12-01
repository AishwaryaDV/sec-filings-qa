# Decisions

Choices the build brief leaves open, the default picked, and why. The owner may change any of
these.

| Date | Decision | Choice | Rationale |
| --- | --- | --- | --- |
| 2026-11-29 | Shared code | Copied from Project A at `1041f52` (A's main after PR #9), not imported | Brief rule 7; see `docs/from-project-a.md` |
| 2026-11-29 | Hosting | The owner's own server (Ubuntu + nginx + systemd), frontend and backend, like Project A | Owner self-hosts all full-stack projects; replaces the brief's Vercel + Render |
| 2026-11-29 | Database | Postgres with pgvector, in Docker locally and on the owner's server in production | Replaces the brief's Supabase; the same image runs in CI as a service |
| 2026-11-29 | LLM backend | `anthropic_api` with the owner's key in production, Gemini as fallback; `claude_sdk` (the owner's Claude login) only for local testing and recording | Same as Project A; a hosted product pays for calls with a key |
| 2026-11-29 | Companies | The brief's 10: AAPL, MSFT, KO, PEP, WMT, TGT, F, GM, NKE, UAA; **Lululemon (LULU)** replaces Under Armour if its filings cause trouble | Confirmed by the owner. Five comparable pairs across five industries with a mix of fiscal-year ends. Under Armour changed its fiscal year in 2022 (a 10-KT transition report), so its two chosen filings are checked at download |
| 2026-11-29 | Fiscal year label | Year of the period-end date, with the full date shown in the UI | Brief default |
| 2026-11-29 | Item 8 financial statements | Skipped in v1 | Brief default |
| 2026-11-29 | Streaming | Validated JSON sent whole; the UI fades the text in | Brief default |
| 2026-11-29 | Reranker | Not built unless the eval shows a ranking problem | Brief default |
| 2026-11-29 | Company that will not parse | Swap for a same-industry company | Brief default |
| 2026-11-29 | XBRL figures tool, MCP server | Not built until everything else is done | Brief stretch items |
| 2026-11-29 | `SEC_USER_AGENT` | The owner's GitHub identity (name Aishwarya, her commit email), set in the local `.env` only | Owner's answer; the SEC requires a name and email on every request |
| 2026-11-29 | GitHub repo | `AishwaryaDV/sec-filings-qa` (public), created by the Mayor on the owner's instruction | |
| 2026-11-29 | Frameworks (LangChain) | The product is hand-built (no LangChain, LlamaIndex or similar), as the brief requires. **One exception:** after M7, a separate LangChain version of the same Q&A is built on the same database and scored on the same 60 questions as an experiment (accuracy, citations, refusals, cost) | Owner's choice. Shows both the hand-built pipeline and the standard framework, compared with measured numbers. The LangChain version never serves users and does not touch the product's replay, citation checks or CI gate |
| 2026-11-30 | SEC request rate | 5 requests per second, one limiter per process, at most 5 tries with backoff that honours `Retry-After` | The SEC's published maximum is 10 per second (read 2026-11-30); the brief asks to stay far under it |
| 2026-11-30 | Under Armour | Kept: its two newest filings (years ending 2026-03-31 and 2025-03-31) are plain 10-Ks; the 2022 transition report (10-KT) is older and skipped by the form filter | Lululemon swap not needed |
| 2026-11-30 | Local database port | 5440 on localhost (`SECQA_DB_PORT` overrides) | 5433 was already in use on the development machine |
| 2026-11-30 | Hidden elements | Removed, as the brief says; the parser warns if a hidden element outside the inline-XBRL header holds prose | Checked on real filings: hidden content is one machine-data block plus empty layout cells |
| 2026-11-30 | Running headers | Short lines repeated 5+ times (digits ignored) are dropped, but never a line that reads as a sentence (5+ words ending in . ! ?) | The plain rule also dropped real short sentences; found by the test excerpts |
| 2026-11-30 | PepsiCo Item 7 | Override ends it at "Consolidated Statement of Income" | PepsiCo puts its financial statements inside Item 7; Item 8 is not indexed in v1 |
| 2026-11-30 | Short items kept as found | Microsoft, Nike and Under Armour's Item 3 and PepsiCo's Item 7A are a few lines that refer to another section | That is how those companies file them; they are indexed as written, and only Items 1, 1A and 7 have a minimum |
| 2026-11-30 | Microsoft page footers | Its bare "Item 1A"-style page footers stay in the text as tiny noise | Its real headings look identical, so removing them risks losing real headings; the longest-span rule already picks the right span |
| 2026-11-30 | Test excerpts | The three fixtures copy real filings' heading markup (Apple, Walmart, Microsoft) with shortened body text | Full filings are 1.5-8 MB; the markup is what parsing depends on |
| 2026-12-01 | Embedding model | BAAI/bge-small-en-v1.5 through fastembed 0.9.1, vectors normalised, recorded in the `meta` table | Brief default. Model card read 2026-12-01: 384 dimensions, 512 tokens, cosine similarity, query prefix for queries only |
| 2026-12-01 | Query prefix | Added by our code ("Represent this sentence for searching relevant passages: ") | fastembed's `query_embed` does not add it for this model (checked: same vector as plain `embed`) |
| 2026-12-01 | Chunk count | 2,900 chunks, below the brief's 5,000-10,000 estimate | The estimate assumed smaller chunks; ours average 378 tokens, close to the 350 target, and Item 8 is not indexed |
| 2026-12-01 | Risk headings | In Item 1A a short line (40 words or fewer) followed by a longer paragraph starts a chunk; bullets never do; a section under 40 words (a category title or intro) is folded into the next risk | Bold is not kept in the parsed text, so headings are found by shape; the two exceptions came from Nike's bullet lists and Microsoft's category titles |
| 2026-12-01 | Index sync | The embed step deletes chunks that the current chunk files no longer contain | Keeps the index identical to the chunk files when the parser or chunker changes, instead of leaving stale rows |
| 2026-12-01 | Repeated page headings | Removed inside each item (Ford's "Item 1A. Risk Factors (Continued)", Microsoft's bare "Item 1A" footers); a footer joined to a real subheading keeps the subheading | Found by the retrieval probe: a page header had become a chunk heading |
| 2026-12-01 | Drafting the questions | Drafted by the build agent from the parsed filings, one company pair at a time, each with its verbatim evidence quote; checked mechanically (quote in filing, number in quote, phrases in evidence, latest-year evidence for questions naming no year) | The brief allows the agent to draft; the quotes make the owner's check a confirmation instead of a search |
| 2026-12-01 | Refusal questions | 10 written by hand: 3 not-indexed company (one mixed with an indexed one), 2 not-indexed year, 2 forecast, 2 investment advice (one inside a comparison), 1 off topic | Matches the brief's counts; the mixed cases test refusing instead of half-answering |
| 2026-12-01 | Split | Stratified by type with seed 42: single 17/8, compare 10/5, numeric 7/3, refuse 6/4 (40 tune / 20 holdout); never moved once written | Brief: 40 tune, 20 holdout, fixed seed |
| 2026-12-01 | Gold for retrieval | A retrieved chunk counts when its (company, fiscal year, item) matches an evidence quote's | The evidence quotes are the verified ground truth |
| 2026-12-01 | Retrieval baseline | The first baseline (`eval/retrieval_baseline.json`) is written from verified questions only, after the owner's check; the M4 plain search scores Hit@5 0.88, MRR 0.63, right-filing 0.48, comparison balance 0.70 on the 34 verified tune questions. Its one holdout run (Hit@5 1.0, MRR 0.73, right-filing 0.54, balance 0.60) is the filters-off holdout result for the M6 experiments and is not rerun | Unverified questions never count in a reported or committed number |
| 2026-12-01 | Owner verification | Two independent audits by fresh agents (26 then 25 fixes, reviewed each time), then the owner verified all 60; `check()` now also rejects phrases that repeat the question or appear in the other compared company's evidence | A wrong answer must not pass by restating the question or quoting the other company |
| 2026-12-01 | Ordinary-word company names | Apple, Target, Ford and Coke count only when capitalised or followed by a cue ("Inc", "stock", "10-K", "annual report", "filing", a possessive); tickers count in capitals, and "F" only as "$F" or "(F)" | Brief rule; the possessive cue is needed for lowercase questions such as "why did apple's margin go up" |
| 2026-12-01 | Companies not indexed | A capitalised name with a corporate suffix ("Costco Wholesale Corp") is refused even beside an indexed company; a bare capitalised possessive ("Tesla's") only when no indexed company is named | "the Justice Department's lawsuit" in an Apple question must not refuse |
| 2026-12-01 | Year in a name | A year followed by "restructuring", "plan", "program", "notes" or "agreement" is a name, not the period | "Under Armour's 2025 restructuring plan" is reported in the 2026 filing |
| 2026-12-01 | "products" item hint dropped | The brief's Item 1 hint list minus "products" | On tune it sent two risk questions (weight-loss drugs, a customer going bust) to Item 1 only; Hit@5 0.94 to 1.00 |
| 2026-12-01 | Filter chips | Companies or years chosen in the UI override the detected ones, and the understanding line says so | Brief: API filters |
| 2026-12-01 | Model fallback | understand() takes an optional fallback callable, used only when no company is found and no refusal matched; M7 wires it to the model with the budget and cache | Keeps understand.py free of model calls and testable |
| 2026-12-01 | Retrieval SQL | One query for every mode: targets as parallel ticker/year arrays, optional item array, ties broken by chunk id; `hnsw.iterative_scan = strict_order` on every connection | Repeatable results; a filtered search through the HNSW index could otherwise return too few rows (the planner currently uses the filter index and an exact sort) |
| 2026-12-01 | Token budget | Evidence cut to 3,000 tokens keeping each target's best chunk first, then by score | A comparison never loses a company to the budget |
| 2026-12-01 | Retrieval experiments | Both run on tune, then once on holdout (table in the README). Shipped: filters on, per-company search | Filters lift right filing from 0.46 to 1.00; per-company search keeps comparisons balanced (combined lost a company on holdout) |
| 2026-12-01 | Holdout runs | The plain, shipped and both experiment holdout runs were made once each and are not rerun. They predate the id tie-break fix, which moved some tune MRRs by about 0.01 | Brief: never tune on holdout; run it once |
| 2026-12-01 | Retrieval baseline | Now the shipped pipeline on tune (Hit@5 1.00, MRR 0.93); the M4 plain baseline stays in the results table | The CI gate compares like with like and refuses a baseline from another searcher |
| 2026-12-01 | CI fixture index | 1,223 chunks (2.7 MB gzipped) that the tune searches consider, with their embeddings and ids; the embedding model is downloaded in CI and cached | Reproduces the full-index metrics exactly; the full index is too big to commit and too slow to rebuild in CI |

## Open questions for the owner

None right now.
