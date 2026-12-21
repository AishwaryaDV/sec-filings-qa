PYTHON ?= python3
VENV := .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
RUFF := $(VENV)/bin/ruff

.PHONY: setup db-up db-down ingest item-report probe questions eval-retrieval experiments eval-answers record-answers ci-fixture test lint run demo web db-dump clean

setup: ## Create the virtualenv and install the package
	@$(PYTHON) -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11+ is required; run: make setup PYTHON=python3.11")'
	$(PYTHON) -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements-dev.lock
	$(PIP) install --no-deps -e .

db-up: ## Start Postgres with pgvector in Docker and wait until it accepts connections
	docker compose up -d --wait db

db-down: ## Stop the local database (data is kept in a Docker volume)
	docker compose down

ingest: ## Download SEC filings into data/raw and the filings table (owner's machine only)
	$(PY) scripts/ingest.py --step all

item-report: ## Items found per filing, with word counts; saves docs/item-report.md
	$(PY) scripts/item_report.py --write

probe: ## Understanding and top evidence for the ten probe questions; saves docs/retrieval-probe.md
	$(PY) scripts/retrieval_probe.py --file eval/probe_questions.txt --write docs/retrieval-probe.md

questions: ## Rebuild eval/questions.yaml from the drafts, check it, and refresh the review sheet
	$(PY) -m eval.build_questions
	$(PY) -m eval.review_sheet

eval-retrieval: ## Retrieval and understanding metrics on the verified tune questions (no model)
	$(PY) -m eval.run_retrieval --split tune --gate

experiments: ## Both retrieval experiments on tune (filters off, one combined search)
	$(PY) -m eval.run_retrieval --split tune --config eval/configs/filters_off.yaml
	$(PY) -m eval.run_retrieval --split tune --config eval/configs/combined.yaml

eval-answers: ## Answer metrics on the tune questions, replayed from eval/llm_cache (no model call)
	$(PY) -m eval.run_answers --split tune --mode replay --gate

record-answers: ## Re-record tune answers with a real model (BACKEND=claude_sdk for a local login)
	$(PY) -m eval.run_answers --split tune --mode record $(if $(BACKEND),--backend $(BACKEND),)

ci-fixture: ## Rebuild the small CI index from the full local index (after retrieval changes)
	$(PY) -m eval.ci_fixture build

test: ## Run the test suite (everything except live_llm)
	$(PY) -m pytest -m "not live_llm"

lint: ## Ruff lint and format check
	$(RUFF) check .
	$(RUFF) format --check .

run: ## Start the FastAPI backend on :8000
	$(VENV)/bin/uvicorn secqa.api:app --host 0.0.0.0 --port 8000

db-dump: ## Dump the filings and chunks for the server (data/secqa.dump; restore: deploy/README.md)
	docker compose exec -T db pg_dump -U secqa -d secqa -Fc \
		--exclude-table-data=api_requests --exclude-table-data=answers --exclude-table-data=feedback \
		> data/secqa.dump
	@ls -lh data/secqa.dump

demo: ## API on :8000 replaying the recorded eval answers (no model, no key); try the tune questions
	LLM_MODE=replay LLM_CACHE_DIR=eval/llm_cache ALLOWED_ORIGINS=http://localhost:3000 \
		$(VENV)/bin/uvicorn secqa.api:app --port 8000

web: ## The site on :3000 against the API on :8000
	cd web && npm install && NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev

clean: ## Remove caches and build artifacts
	rm -rf .pytest_cache .ruff_cache build dist *.egg-info src/*.egg-info
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
