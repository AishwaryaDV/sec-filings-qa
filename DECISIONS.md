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

## Open questions for the owner

1. **Eval questions:** the 60 questions are drafted by the agent, but only count after you check
   each one against the real filing (about 4 hours, at M5).
