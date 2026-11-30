"""FastAPI backend. Milestone 1 is the shell copied from Project A: health, examples, the
streaming helper, client-IP hashing behind nginx, CORS deny-by-default and the daily caps.
The question endpoints (/api/ask, /api/chunks, /api/feedback, /api/companies) arrive in M8.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from secqa import store
from secqa.config import Settings

logger = logging.getLogger("secqa.api")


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


def ip_hash(request: Request, trusted_proxies: set[str]) -> str:
    """A short hash of the client IP: enough to count requests, never stored in the clear."""
    return hashlib.sha256(client_ip(request, trusted_proxies).encode()).hexdigest()[:16]


def sse(event: str, data: dict[str, Any]) -> str:
    """One server-sent event."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    ready = llm_ready(settings)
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

    @app.get("/api/examples")
    def examples() -> dict[str, Any]:
        return {"examples": []}  # cached example answers arrive with /api/ask (M8)

    app.state.settings = settings
    return app


app = create_app()
