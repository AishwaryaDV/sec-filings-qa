"""Configuration: non-secret settings from config.yaml, secrets and switches from .env.

Same pattern as Project A: ``config.yaml`` holds settings that experiments change (retrieval
knobs), ``.env`` holds secrets and runtime switches, and both load through pydantic so the rest of
the code sees typed objects.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RetrievalConfig(BaseModel):
    """Hybrid-search settings (brief: Retrieval). Experiments flip use_filters / per_company."""

    k_vector: int = 20
    k_fulltext: int = 20
    rrf_constant: int = 60
    k_single: int = 6
    k_per_company: int = 4
    relax_below: int = 3  # fewer hits with the item filter -> repeat without it
    max_evidence_tokens: int = 3000
    use_filters: bool = True
    per_company: bool = True
    use_glossary: bool = True  # add config/glossary.yaml's filing terms to the keyword search
    rerank: bool = False  # re-order each search's candidates with a cross-encoder
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    rerank_candidates: int = 20  # how many hybrid results per search the reranker reads


class AppConfig(BaseModel):
    """The parsed contents of config.yaml."""

    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)


class Settings(BaseSettings):
    """Secrets and runtime switches, read from the environment / .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://secqa:secqa@localhost:5440/secqa"
    sec_user_agent: str = ""  # "Name email"; downloads refuse to run without it

    llm_backend: Literal["claude_sdk", "anthropic_api", "gemini"] = "anthropic_api"
    llm_mode: Literal["live", "record", "replay"] = "replay"
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None
    daily_llm_budget: int = 200
    llm_calls_db: str = "data/llm_calls.sqlite"  # the model call log and daily budget counter
    llm_cache_dir: str = "data/llm_cache"  # model replies; eval/llm_cache replays the eval locally

    allowed_origins: str = ""  # comma-separated CORS origins (empty = deny cross-origin)
    trusted_proxies: str = "127.0.0.1,::1"  # peers whose X-Forwarded-For we trust (nginx)
    # Key for the visitor IP hash, so a stored hash cannot be turned back into an address. Empty:
    # a random key per process (per-visitor counts then restart with the service).
    ip_hash_secret: str = ""
    # Public /api/ask caps. Keep the global cap below daily_llm_budget.
    visitor_daily_cap: int = Field(default=20, ge=0)
    global_daily_cap: int = Field(default=150, ge=0)
    max_question_chars: int = Field(default=500, ge=1)  # longer questions get HTTP 422


def load_config(path: str | Path = "config.yaml") -> AppConfig:
    """Load and validate config.yaml (missing keys fall back to the defaults above)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return AppConfig(**data)
