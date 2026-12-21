# Deploying sec-filings-qa

Self-hosted on Ubuntu + nginx, the same way as the owner's other projects (safe-db-mcp): the
FastAPI backend (`/api`) and the Next.js site (`/`) run as two systemd services behind nginx,
from a checkout in `/opt`. The one addition is Postgres with pgvector on the same server.

## Layout

```
/opt/sec-filings-qa          # this repo
  .venv/                     # Python venv (backend)
  .env                       # server secrets + switches (NOT in git)
  data/                      # embedding model, model reply cache, call log (created on first run)
  web/                       # Next.js site (built in place)
```

Ports: API on 127.0.0.1:8100, site on 127.0.0.1:3100 (safe-db-mcp uses 8000 / 3000), Postgres
on 127.0.0.1:5432. Only nginx is public.

## 1. Postgres with pgvector 0.8+

Ubuntu's own `postgresql-*-pgvector` packages can be older than 0.8, which this app needs (its
filtered vector search uses `hnsw.iterative_scan`). Use the PostgreSQL project's apt repository:

```bash
sudo apt install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
sudo apt install -y postgresql-18 postgresql-18-pgvector

sudo -u postgres psql -c "CREATE ROLE secqa LOGIN PASSWORD '<a strong password>'"
sudo -u postgres psql -c "CREATE DATABASE secqa OWNER secqa"
sudo -u postgres psql -d secqa -c "CREATE EXTENSION vector"
sudo -u postgres psql -d secqa -c "SELECT extversion FROM pg_extension WHERE extname = 'vector'"  # 0.8.x
```

## 2. The data

Ingestion runs on the development machine, not the server (it downloads from the SEC and embeds
2,900 passages). Copy the finished tables across:

```bash
# development machine
make db-dump                                   # -> data/secqa.dump (filings, chunks, meta)
scp data/secqa.dump <server>:/tmp/

# server
sudo -u postgres pg_restore --no-owner --role=secqa -d secqa /tmp/secqa.dump
sudo -u postgres psql -d secqa -c "SELECT count(*) FROM chunks"   # 2,900
```

Then check it matches the source exactly (counts, every chunk hash, embedding model, pgvector
0.8+, the vector index), from the development machine through an SSH tunnel:

```bash
ssh -N -L 5433:127.0.0.1:5432 <server> &
python scripts/verify_restore.py postgresql://secqa:secqa@localhost:5440/secqa \
    postgresql://secqa:<password>@localhost:5433/secqa        # "OK: identical"; size ~31 MB
```

## 3. The app

```bash
sudo adduser --system --group secqa
sudo git clone https://github.com/AishwaryaDV/sec-filings-qa /opt/sec-filings-qa
cd /opt/sec-filings-qa && sudo chown -R secqa:secqa .

# Backend (Python 3.11+); the first start downloads the embedding model (~65 MB) into data/
# requirements.lock pins every package to the version the tests passed with
sudo -u secqa python3 -m venv .venv
sudo -u secqa .venv/bin/pip install -r requirements.lock && sudo -u secqa .venv/bin/pip install --no-deps .

# Site: one domain for the site and the API, so the API URL is empty (same origin)
cd web && sudo -u secqa npm ci && sudo -u secqa env NEXT_PUBLIC_API_URL= npm run build && cd ..
```

## 4. Server `.env`

```ini
DATABASE_URL=postgresql://secqa:<password>@127.0.0.1:5432/secqa
LLM_BACKEND=anthropic_api           # the host's own key; falls back to Gemini on error
LLM_MODE=live
ANTHROPIC_API_KEY=...               # lives only here, never committed
GEMINI_API_KEY=...                  # optional fallback
DAILY_LLM_BUDGET=200
VISITOR_DAILY_CAP=20
GLOBAL_DAILY_CAP=150                # keep below DAILY_LLM_BUDGET
ALLOWED_ORIGINS=                    # same origin behind nginx: no cross-origin access
TRUSTED_PROXIES=127.0.0.1,::1       # nginx; its X-Forwarded-For gives the visitor IP for the caps
IP_HASH_SECRET=...                  # openssl rand -hex 32; keys the visitor IP hash
```

`chmod 600 .env` and owner `secqa`.

## 5. Services and nginx

```bash
sudo cp deploy/sec-filings-qa-api.service deploy/sec-filings-qa-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sec-filings-qa-api sec-filings-qa-web

sudo cp deploy/nginx.conf /etc/nginx/sites-available/sec-filings-qa   # set server_name first
sudo ln -s /etc/nginx/sites-available/sec-filings-qa /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d <host>                                           # TLS
```

## 6. Check it, then warm the examples

```bash
curl -fsS https://<host>/api/health        # status ok, database ok, llm_ready true
curl -fsS https://<host>/api/companies | head -c 300
.venv/bin/python scripts/warm_examples.py https://<host>    # stores the example answers once
systemctl status sec-filings-qa-api sec-filings-qa-web
```

`llm_ready: false` means the key is missing (the site, examples already stored, refusals and the
eval page still work; new questions do not).

## Updating

```bash
cd /opt/sec-filings-qa && sudo -u secqa git pull
sudo -u secqa .venv/bin/pip install -r requirements.lock && sudo -u secqa .venv/bin/pip install --no-deps .
cd web && sudo -u secqa npm ci && sudo -u secqa env NEXT_PUBLIC_API_URL= npm run build && cd ..
sudo systemctl restart sec-filings-qa-api sec-filings-qa-web
```

If the answer prompt changed, stored answers are not reused (the cache key includes the prompt
hash); run `warm_examples.py` again.
