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
make test      # test suite
make lint      # ruff lint + format check
```

## Licence

MIT. See [`LICENSE`](LICENSE).
