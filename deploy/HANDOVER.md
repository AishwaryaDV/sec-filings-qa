# Handover: deploying sec-filings-qa

For the agent that deploys the owner's projects. The full bring-up steps are in
[`README.md`](README.md) in this folder; this page is the checklist around them.

## What is being deployed

- A **FastAPI backend** (`/api`) and a **Next.js site** (`/`), behind nginx on one domain.
- **Postgres with pgvector** on the same server, holding the 20 filings' 2,900 passages (31 MB).
  The data is **copied from the owner's machine**, never downloaded on the server (the server
  never contacts the SEC).
- The MCP server (`secqa-mcp`) is not hosted: users run it locally.

## Server requirements

| Need | Version / value |
|---|---|
| OS | Ubuntu with systemd, nginx and certbot |
| Postgres | 18 with **pgvector 0.8 or newer**, from the PostgreSQL apt repository (Ubuntu's own pgvector package can be older; README step 1) |
| Python | 3.11 or newer |
| Node.js | 20 |
| Ports | API 127.0.0.1:8100, site 127.0.0.1:3100, Postgres 127.0.0.1:5432 (safe-db-mcp, if on the same server, uses 8000 / 3000) |
| Memory | about 700 MB: the API loads a 65 MB embedding model (one worker), plus the site and Postgres |
| Disk | about 1.5 GB with `.venv`, `web/node_modules` and the database |

## What to get from the owner's machine

`data/secqa.dump`, made there with `make db-dump` (about 7 MB). The `safe_db` agent can produce
it; it is not in git. Restore it as in README step 2, then check it with
`scripts/verify_restore.py` (expected: `OK: identical`, 20 filings, 2,900 chunks).

## Secrets and settings (in `/opt/sec-filings-qa/.env`, mode 600, never committed)

| Name | Value |
|---|---|
| `DATABASE_URL` | `postgresql://secqa:<password>@127.0.0.1:5432/secqa` |
| `LLM_BACKEND` | `anthropic_api` |
| `LLM_MODE` | `live` |
| `ANTHROPIC_API_KEY` | the owner's credited key |
| `GEMINI_API_KEY` | optional: fallback when the Anthropic call fails |
| `DAILY_LLM_BUDGET` | `200` |
| `VISITOR_DAILY_CAP` / `GLOBAL_DAILY_CAP` | `20` / `150` (keep the global cap below the budget) |
| `ALLOWED_ORIGINS` | empty: site and API share one domain |
| `TRUSTED_PROXIES` | `127.0.0.1,::1` (nginx on the same host) |
| `IP_HASH_SECRET` | a new random value: `openssl rand -hex 32` (keys the visitor IP hash) |

Never set `LLM_BACKEND=claude_sdk` on a server. Build the site with `NEXT_PUBLIC_API_URL=` (empty,
same origin).

## Steps

1. README step 1: Postgres 18 + pgvector 0.8+, the `secqa` role and database, `CREATE EXTENSION
   vector`.
2. README step 2: restore `secqa.dump`, run `verify_restore.py`.
3. README step 3: system user, clone to `/opt/sec-filings-qa`, venv and install, build the site.
4. README step 4: write `.env`.
5. README step 5: install the two systemd units and the nginx site (real `server_name`), certbot.
6. README step 6: the checks below, then `scripts/warm_examples.py https://<domain>` once (stores
   the example answers; about 5 questions, roughly $0.20).

## Check it works

```bash
curl -fsS https://<domain>/api/health
# {"status":"ok", "backend":"anthropic_api", "llm_ready":true, "database":{"ok":true, ...}}
curl -fsS https://<domain>/api/companies | head -c 200     # ten companies with fiscal years
```

1. **Live model test (uses the key; about 4 cents):** ask "Compare Ford and GM on tariffs".
   Expected: the understanding line names Ford and General Motors, a table with a cited cell per
   company, and figures of about $3 billion (Ford) and $3.1 billion (GM). Clicking a citation
   opens the passage with a sec.gov link.
2. **Refusals cost nothing:** "Should I buy Ford stock?" returns the investment-advice refusal
   instantly; "What are Tesla's risks?" lists the indexed companies.
3. **Rate cap:** the 21st new question from one visitor in a day shows the daily-limit message
   (HTTP 429); the examples still work.
4. `/eval` shows the results; `systemctl status sec-filings-qa-api sec-filings-qa-web` both
   active; `journalctl -u sec-filings-qa-api` shows no errors.

## After it is live

Send the live URL back to the `safe_db` agent (or the owner), so the README's
"Live demo: link added at deploy" line can be filled in through the normal PR flow.

## If something fails

- `llm_ready: false`: the key is missing from `.env` or the service did not reload it.
- `database.ok: false`: Postgres is down or `DATABASE_URL` is wrong.
- The API log warns "pgvector is older than 0.8": install pgvector from the PostgreSQL
  repository; filtered searches can return too few passages otherwise.
- The first question after a restart is slow: the embedding model loads on first use (seconds).
- A "credit balance is too low" error in the log: the key has no credit.
