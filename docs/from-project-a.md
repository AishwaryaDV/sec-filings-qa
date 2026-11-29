# What Project B takes from Project A

Step 0 of the build brief (`docs/PROJECT_B_BRIEF.txt`): read Project A first, record what is copied,
where A's real code differs from what the brief assumes, and what B should avoid. The owner reads
this before milestone M1 is merged.

## Source

- Repo: [AishwaryaDV/safe-db-mcp](https://github.com/AishwaryaDV/safe-db-mcp)
- Copied from commit **`adba122`** (main after PR #8, plus the `response_schema` fix below;
  re-pinned to its merge commit once it lands on main).
- Rule from the brief: code is **copied, not imported**. A bug fixed in copied code is fixed in B
  and reported to the owner so A can be patched too.

## Files B copies

| A file | B file | What changes |
| --- | --- | --- |
| `src/safedb/llm_client.py` | `src/secqa/llm_client.py` | Support one `calculate` tool call; keep backends, modes, cache, budget guard, `llm_calls`, the fixed Gemini fallback and the `response_schema` enforcement |
| `src/safedb/config.py` (`Settings` pattern) | `src/secqa/config.py` | New keys: `DATABASE_URL`, `SEC_USER_AGENT`, retrieval settings; keep the caps as settings |
| `src/safedb/api.py` (helpers only) | `src/secqa/api.py` | Copy `_client_ip` / `_ip_hash` (trusted-proxy IP), the atomic `_try_record_request` cap, `_sse`, body/question size limits, CORS deny-by-default, `/api/health`. New endpoints; visitor cap 20/day; question cap 500 chars (422) |
| `eval/run_eval.py`, `score.py`, `compare.py` (layout and CLI) | `eval/` | Same file shapes, `--mode live\|record\|replay`, `--trial`, `--write-baseline`, `--replay-run`, recorded settings per run, request-count budget check. New metrics (retrieval, citations, refusals); none of A's SQL result comparison |
| `eval/claude_runner.py` ideas only | — | B answers in one model call, not an agent loop, so the per-question Agent SDK runner is not needed |
| `.github/workflows/ci.yml` | same | Add a Postgres + pgvector service, a live retrieval-metrics job and a replay answer-metrics job; keep the Chinook-style cache idea for downloaded data |
| `pyproject.toml`, `Makefile`, ruff (pinned) and pytest markers | same | Add dependencies; add a `retrieval` marker; keep `PYTHON ?= python3` with the 3.11 guard |
| `web/` shell (layout, theme, `lib/api.ts`, SSE reader) | `web/` | New chat, comparison, source-panel and refusal components |
| `src/safedb/server.py` + `tests/integration/test_server_stdio.py` pattern | optional MCP server (M10) | Different tools |

**Not copied:** `safety.py`, `executor.py`, `db.py`, `hints.py`, `agent.py`, anything SQLite or
Spider, `gold_audit.py`, the SQL result comparison in `score.py`.

## Where A's real code differs from what the brief assumes

1. **`response_schema` was accepted but ignored.** It was part of A's cache key, but neither backend
   sent it to the model. Fixed in A first (`adba122`): both backends now send it (Anthropic
   structured outputs, Gemini JSON mode) and the client validates the final answer, raising
   `SchemaViolation` so a caller can retry, which is what B's answer pipeline needs. Checked live
   on Gemini, including JSON output with the `calculate` tool available.
2. **Backends.** The brief assumes `claude_sdk` + Gemini free tier. A now has three:
   `anthropic_api` (the owner's key; the production default), `gemini` (fallback), and `claude_sdk`
   (the owner's Claude login, local testing only). B follows A: production uses the API key.
3. **Hosting.** The brief plans Vercel + Render + Supabase. The owner self-hosts everything on her own
   server (Ubuntu + nginx + systemd), as A does in `deploy/`. B runs Postgres with pgvector on that
   server instead of Supabase. Recorded in `DECISIONS.md`.
4. **No live smoke workflow.** The brief's manual `workflow_dispatch` smoke job was never added in A.
   B adds it.
5. **Model ids.** A's API default is `claude-sonnet-5`; the eval ran on `claude-sonnet-5-5` through
   the Claude login. B should pick one model id and record it in every run.
6. **`llm_calls` lives in a SQLite file** in A (the audit database). B keeps the copied client's
   call log as-is, in its own small SQLite file (`LLM_CALLS_DB`), so the client stays a faithful
   copy; B's own tables (filings, chunks, answers, feedback, the request caps) are in Postgres.

## Bugs and slow spots in A that B should avoid

- **The Gemini fallback never worked** until 2026-11-28: it sent the Claude model name to Gemini
  (404), and with no Gemini key it hid the real error. Fixed in A; B copies the fixed version.
- **Unpinned ruff broke CI for weeks** (formatter changed between versions). Pin dev tools.
- **Replay keys must cover everything the model sees.** A twice had runs that would silently reuse
  old answers or stop replaying after a default changed. B records every model-visible setting per
  run, and CI replays every committed run.
- **Fake models in tests hide real bugs.** A's fallback test used a fake that ignored the model
  argument. B's fakes assert on what they were asked.
- **Unauthenticated downloads in CI hit rate limits.** Cache downloaded data in CI.
- **Recording is slow** (about 10 s per question on Sonnet). Budget time for repeat runs.

## Lessons from A's "what it got wrong" that apply to B

- **One run is not a result.** A's scores moved by up to 3 of 26 questions between identical runs.
  B reports answer metrics as the average of repeat runs with their range.
- **Grade what the user sees.** A graded the model's last query while the model answered in prose.
  B grades the validated JSON answer it actually shows.
- **Prompt wording moved accuracy more than anything else** (35.9% → 64.1% from one rule). B versions
  its prompt (`prompts/answer.md`) and records its hash in every run, as the brief asks.
- **Benchmark answers can be wrong.** B's 60 questions are verified by the owner against the real
  filings before they count, which the brief already requires.
- **Keep the held-back set untouched.** A's holdout was read while diagnosing failures, so later
  runs on it mean less. B runs holdout once, at the end.
- **Silent caps cost answers.** A's server cut a requested `LIMIT 500` to 100 without saying so.
  B's evidence-token budget and chunk limits must be visible in the result (what was dropped).
