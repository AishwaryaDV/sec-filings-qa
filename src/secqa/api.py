"""FastAPI backend (brief: API).

Endpoints:
- GET  /api/health          liveness and database check
- GET  /api/companies       indexed companies with their fiscal years and period end dates
- POST /api/ask             {question, companies?, years?}; streams understanding, evidence, final
- GET  /api/chunks/{id}     one chunk for the source panel, with its sec.gov link
- POST /api/feedback        {answer_id, rating: up|down, note?}
- GET  /api/examples        example questions; asking one returns its stored answer for free
- GET  /api/eval/latest     the committed eval baselines, for the /eval page
- GET  /api/quota           questions left today for this visitor

Costs and limits: a question refused in code (advice, forecasts, unknown company or year,
off topic) and a repeat of a stored answer (same normalised question, filters and prompt) cost
nothing and do not count. Anything that needs the model counts against the visitor cap (by
hashed IP) and the global cap, checked before the stream starts so going over is a plain HTTP
429 with {message, examples_url}. Questions over 500 characters are a 422. Evidence text is sent
as plain text; the page escapes it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from secqa import answer, store
from secqa import retrieve as retrieval
from secqa.companies import load_companies
from secqa.config import Settings, load_config
from secqa.understand import Query, understand

logger = logging.getLogger("secqa.api")

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = [
    "Compare Ford and GM on electric vehicles",
    "What does Target say about supply chain risk?",
    "How much did Walmart's revenue grow in its latest fiscal year?",
    "Who do Coca-Cola and PepsiCo say they compete against?",
    "What did Under Armour say about cybersecurity?",
    "Should I buy Ford stock?",
]
LIMIT_MESSAGE = (
    "You have reached today's question limit. The example questions still work, and the limit "
    "resets at midnight UTC."
)


def llm_ready(settings: Settings) -> bool:
    """Whether the selected backend can answer live: replay needs no model, the keyed backends
    need their key, and claude_sdk uses a local login that cannot be checked here."""
    if settings.llm_mode == "replay":
        return True
    if settings.llm_backend == "anthropic_api":
        return bool(settings.anthropic_api_key)
    if settings.llm_backend == "gemini":
        return bool(settings.gemini_api_key)
    return True


def client_ip(request: Request, trusted_proxies: set[str]) -> str:
    """The real client IP for the caps.

    Behind nginx the direct peer is always the proxy, so the client comes from
    ``X-Forwarded-For``, but only when the peer is a trusted proxy. nginx appends the real client
    as the last entry, which the client cannot spoof. An untrusted peer's header is ignored.
    """
    peer = request.client.host if request.client else "unknown"
    if peer in trusted_proxies:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[-1].strip() or peer
    return peer


def ip_hash(request: Request, trusted_proxies: set[str], secret: bytes) -> str:
    """A short keyed hash of the client IP: enough to count requests, never stored in the clear.
    Keyed, because an unkeyed hash of an IPv4 address is reversed by hashing all 2^32 of them."""
    ip = client_ip(request, trusted_proxies).encode()
    return hmac.new(secret, ip, hashlib.sha256).hexdigest()[:16]


def sse(event: str, data: dict[str, Any]) -> str:
    """One server-sent event."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def cache_key(
    question: str,
    companies: list[str] | None,
    years: list[int] | None,
    period: str | None = None,
) -> str:
    normalised = re.sub(r"\s+", " ", question.strip().lower()).rstrip("?.! ")
    payload = json.dumps(
        [normalised, sorted(companies or []), sorted(years or []), period, answer.prompt_hash()]
    )
    return hashlib.sha256(payload.encode()).hexdigest()


# --- request bodies ---------------------------------------------------------------------------


class AskBody(BaseModel):
    question: str = Field(min_length=1)
    companies: list[str] | None = None  # tickers from the UI chips; override detection
    years: list[int] | None = None  # fiscal years from the UI; override detection
    period: Literal["latest", "previous", "both"] | None = None  # or a period, per company


class FeedbackBody(BaseModel):
    answer_id: int
    rating: Literal["up", "down"]
    note: str | None = Field(default=None, max_length=1000)


# --- event payloads -------------------------------------------------------------------------


def understanding_event(query: Query, catalog) -> dict[str, Any]:
    ends = {(f.ticker, f.fiscal_year): f.period_end for fs in catalog.values() for f in fs}
    return {
        "companies": query.companies,
        "periods": [
            {"ticker": t, "fiscal_year": y, "period_end": ends[(t, y)].isoformat()}
            for t, y in query.targets
            if (t, y) in ends
        ],
        "items": query.items,
        "intent": query.intent,
        "line": query.understanding_line(),
    }


def evidence_event(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "items": [
            {
                "n": n,
                "chunk_id": c["chunk_id"],
                "label": c["label"],
                "ticker": c["ticker"],
                "item": c["item"],
            }
            for n, c in enumerate(chunks, 1)
        ]
    }


def final_event(answer_id: int | None, response: dict[str, Any]) -> dict[str, Any]:
    return {
        "answer_id": answer_id,
        "response": response,
        "calculations": response.get("calculations", []),
    }


# --- the app --------------------------------------------------------------------------------


class Services:
    """What /api/ask needs, created on first use (the embedding model takes a moment to load)
    and replaceable in tests."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._embedder = None
        self._llm = None
        # Requests run in a thread pool: without the lock, the first few concurrent questions
        # would each load their own copy of the embedding model (found by the load test).
        self._lock = threading.Lock()

    @property
    def embedder(self):
        with self._lock:
            if self._embedder is None:
                from secqa.embed import Embedder

                self._embedder = Embedder()
        return self._embedder

    @property
    def llm(self):
        with self._lock:
            if self._llm is None:
                from secqa.llm_client import LLMClient

                self._llm = LLMClient(self.settings, cache_dir=self.settings.llm_cache_dir)
        return self._llm

    def connect(self):
        return store.connect(self.settings.database_url)


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or Settings()
    services = services or Services(settings)
    ready = llm_ready(settings)
    trusted = {p.strip() for p in settings.trusted_proxies.split(",") if p.strip()}
    ip_secret = settings.ip_hash_secret.encode() or secrets.token_bytes(32)
    if not settings.ip_hash_secret:
        logger.warning("IP_HASH_SECRET is not set; per-visitor counts restart with the service.")
    retrieval_settings = load_config(ROOT / "config.yaml").retrieval
    companies = load_companies()
    by_ticker = {c.ticker: c for c in companies}
    if not ready:
        logger.warning(
            "LLM backend %r is selected but its API key is not set; live answers will fail.",
            settings.llm_backend,
        )
    if settings.global_daily_cap > settings.daily_llm_budget:
        logger.warning(
            "GLOBAL_DAILY_CAP (%d) is above DAILY_LLM_BUDGET (%d); the LLM budget will refuse "
            "live calls before the API cap is reached.",
            settings.global_daily_cap,
            settings.daily_llm_budget,
        )

    app = FastAPI(title="sec-filings-qa")
    # Deny cross-origin by default: without ALLOWED_ORIGINS no CORS middleware is added, so a
    # page on another origin cannot spend the host's model budget through the browser.
    origins = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"]
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        database = store.health(settings.database_url)
        return {
            "status": "ok" if database["ok"] else "degraded",
            "backend": settings.llm_backend,
            "llm_ready": ready,
            "database": database,
        }

    @app.get("/api/companies")
    def list_companies() -> dict[str, Any]:
        from secqa.understand import load_catalog

        with services.connect() as conn:
            catalog = load_catalog(conn)
        return {
            "companies": [
                {
                    "ticker": c.ticker,
                    "name": c.name,
                    "short_name": c.aliases[0],
                    "pair": c.pair,
                    "years": [
                        {"fiscal_year": f.fiscal_year, "period_end": f.period_end.isoformat()}
                        for f in catalog.get(c.ticker, [])
                    ],
                }
                for c in companies
            ]
        }

    @app.get("/api/chunks/{chunk_id}")
    def chunk(chunk_id: int) -> dict[str, Any]:
        with services.connect() as conn:
            found = store.get_chunks(conn, [chunk_id])
        if chunk_id not in found:
            raise HTTPException(404, "no such passage")
        return found[chunk_id]

    @app.post("/api/feedback")
    def feedback(body: FeedbackBody) -> dict[str, Any]:
        with services.connect() as conn:
            store.ensure_answers(conn)
            if not store.answer_exists(conn, body.answer_id):
                raise HTTPException(404, "no such answer")
            feedback_id = store.save_feedback(conn, body.answer_id, body.rating == "up", body.note)
        return {"ok": True, "feedback_id": feedback_id}

    @app.get("/api/examples")
    def examples() -> dict[str, Any]:
        with services.connect() as conn:
            store.ensure_answers(conn)
            stored = {q: store.cached_answer(conn, cache_key(q, None, None)) for q in EXAMPLES}
        return {
            "examples": [
                {
                    "question": q,
                    "cached": stored[q] is not None,
                    "answer_id": (stored[q] or {}).get("id"),
                }
                for q in EXAMPLES
            ]
        }

    @app.get("/api/eval/latest")
    def eval_latest() -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, path in (
            ("answers", ROOT / "eval" / "baseline.json"),
            ("retrieval", ROOT / "eval" / "retrieval_baseline.json"),
        ):
            out[name] = json.loads(path.read_text()) if path.exists() else None
        return out

    @app.get("/api/quota")
    def quota(request: Request) -> dict[str, Any]:
        with services.connect() as conn:
            store.ensure_api_requests(conn)
            used = store.requests_today(conn, ip_hash(request, trusted, ip_secret))
        return {
            "left": max(settings.visitor_daily_cap - used, 0),
            "cap": settings.visitor_daily_cap,
        }

    @app.post("/api/ask")
    def ask(body: AskBody, request: Request):
        from secqa.understand import load_catalog

        if len(body.question) > settings.max_question_chars:
            raise HTTPException(
                422, f"questions are limited to {settings.max_question_chars} characters"
            )
        unknown = [t for t in body.companies or [] if t not in by_ticker]
        if unknown:
            raise HTTPException(422, f"unknown companies {unknown}; indexed: {sorted(by_ticker)}")
        key = cache_key(body.question, body.companies, body.years, body.period)

        with services.connect() as conn:
            store.ensure_answers(conn)
            catalog = load_catalog(conn)
            hit = store.cached_answer(conn, key)
            if hit:  # a stored answer: free, and not counted
                chunks = store.get_chunks(conn, hit["evidence_ids"])
                ordered = [chunks[i] for i in hit["evidence_ids"] if i in chunks]
                query = Query(**hit["query"])
                events = [
                    sse("understanding", understanding_event(query, catalog)),
                    *([sse("evidence", evidence_event(ordered))] if ordered else []),
                    sse("final", final_event(hit["id"], hit["response"])),
                ]
                return StreamingResponse(iter(events), media_type="text/event-stream")

            query = understand(
                body.question,
                catalog,
                companies,
                chosen_companies=body.companies,
                chosen_years=body.years,
                chosen_period=body.period,
            )
            if query.refuse:  # decided in code: free, and not counted
                result = answer.refusal(body.question, query, query.refuse, catalog, companies)
                answer_id = store.save_answer(conn, result, key)
                events = [
                    sse("understanding", understanding_event(query, catalog)),
                    sse("final", final_event(answer_id, result.response)),
                ]
                return StreamingResponse(iter(events), media_type="text/event-stream")

            store.ensure_api_requests(conn)
            if not store.try_record_request(
                conn,
                ip_hash(request, trusted, ip_secret),
                settings.visitor_daily_cap,
                settings.global_daily_cap,
            ):
                return JSONResponse(
                    status_code=429,
                    content={"message": LIMIT_MESSAGE, "examples_url": "/api/examples"},
                )

        def stream() -> Iterator[str]:
            try:
                with services.connect() as conn:
                    nonlocal query
                    if not query.companies:  # nothing found in code: ask the model which company
                        query = understand(
                            body.question,
                            catalog,
                            companies,
                            fallback=answer.model_fallback(services.llm, companies),
                            chosen_years=body.years,
                            chosen_period=body.period,
                        )
                    yield sse("understanding", understanding_event(query, catalog))
                    if query.refuse or not query.targets:
                        reason = query.refuse or "not_in_filings"
                        result = answer.refusal(body.question, query, reason, catalog, companies)
                    else:
                        qvec = services.embedder.embed_query(body.question)
                        found = retrieval.retrieve(
                            conn, query, body.question, qvec, retrieval_settings
                        )
                        chunks = store.get_chunks(conn, [e.chunk_id for e in found.evidence])
                        ordered = [chunks[e.chunk_id] for e in found.evidence]
                        if ordered:
                            yield sse("evidence", evidence_event(ordered))
                            result = answer.generate_answer(
                                services.llm,
                                body.question,
                                query,
                                found.evidence,
                                catalog,
                                companies,
                            )
                        else:
                            result = answer.refusal(
                                body.question, query, "not_in_filings", catalog, companies
                            )
                    reusable = not result.failed_validation
                    answer_id = store.save_answer(conn, result, key if reusable else None)
                    yield sse("final", final_event(answer_id, result.response))
            except Exception:
                logger.exception("ask failed for %r", body.question)
                yield sse("error", {"message": "Something went wrong answering that. Try again."})

        return StreamingResponse(stream(), media_type="text/event-stream")

    app.state.settings = settings
    app.state.services = services
    return app


app = create_app()
