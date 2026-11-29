# Decisions

Choices the build brief leaves open, the default picked, and why. The owner may change any of
these.

| Date | Decision | Choice | Rationale |
| --- | --- | --- | --- |
| 2026-11-29 | Shared code | Copied from Project A at `5e01adf`, not imported | Brief rule 7; see `docs/from-project-a.md` |
| 2026-11-29 | Hosting | The owner's own server (Ubuntu + nginx + systemd), frontend and backend, like Project A | Owner self-hosts all full-stack projects; replaces the brief's Vercel + Render |
| 2026-11-29 | Database | Postgres with pgvector, in Docker locally and on the owner's server in production | Replaces the brief's Supabase; the same image runs in CI as a service |
| 2026-11-29 | LLM backend | `anthropic_api` with the owner's key in production, Gemini as fallback; `claude_sdk` (the owner's Claude login) only for local testing and recording | Same as Project A; a hosted product pays for calls with a key |
| 2026-11-29 | Companies | The brief's 10: AAPL, MSFT, KO, PEP, WMT, TGT, F, GM, NKE, UAA | Default until the owner confirms (M2) |
| 2026-11-29 | Fiscal year label | Year of the period-end date, with the full date shown in the UI | Brief default |
| 2026-11-29 | Item 8 financial statements | Skipped in v1 | Brief default |
| 2026-11-29 | Streaming | Validated JSON sent whole; the UI fades the text in | Brief default |
| 2026-11-29 | Reranker | Not built unless the eval shows a ranking problem | Brief default |
| 2026-11-29 | Company that will not parse | Swap for a same-industry company | Brief default |
| 2026-11-29 | XBRL figures tool, MCP server | Not built until everything else is done | Brief stretch items |
| 2026-11-29 | `SEC_USER_AGENT` | The owner's GitHub identity (name Aishwarya, her commit email), set in the local `.env` only | Owner's answer; the SEC requires a name and email on every request |

## Open questions for the owner

1. **GitHub repo:** please create `AishwaryaDV/sec-filings-qa` (public), or tell the Mayor to,
   before the first push.
2. **Companies:** confirm the 10 companies above, or name swaps (M2).
3. **Eval questions:** the 60 questions are drafted by the agent, but only count after you check
   each one against the real filing (about 4 hours, at M5).
