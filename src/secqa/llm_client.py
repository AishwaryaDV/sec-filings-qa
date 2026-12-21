"""The shared LLM client: Claude and Gemini backends, a response cache, and a quota guard.

Copied from Project A (safe-db-mcp, ``src/safedb/llm_client.py`` at ``adba122``), not imported:
a bug fixed here is reported so A can be patched too. The rest of the code only ever sees the
neutral ``tools`` list and message shape; translation to each backend happens inside it.

Backends (``LLM_BACKEND``):
- ``anthropic_api`` - the owner's Anthropic API key (``ANTHROPIC_API_KEY``); the production
  default. Falls back to Gemini on error when ``GEMINI_API_KEY`` is set.
- ``gemini`` - ``google-genai`` with ``GEMINI_API_KEY``; also the fallback.
- ``claude_sdk`` - the owner's local Claude login through the Claude Agent SDK (the plain
  ``anthropic`` client cannot use a login); testing and recording only, never in production.

``response_schema`` is sent to the model (Anthropic structured outputs, Gemini JSON mode) and the
final answer is validated against it; a mismatch raises ``SchemaViolation`` so the caller can
retry. Every call is written to the ``llm_calls`` table (a small SQLite file, ``llm_calls_db``)
and counted against ``DAILY_LLM_BUDGET``.

Modes (``LLM_MODE``): ``live`` (call the model, no reply cache: the deployed API, whose own
answers table handles repeats), ``record`` (call + cache), ``replay`` (cache only; a miss raises
and says to re-record). CI always runs ``replay``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from secqa.config import Settings

# --- Neutral result types (the LLMResult contract) ---------------------------

logger = logging.getLogger("secqa.llm_client")


class ToolCall(BaseModel):
    id: str = ""
    name: str
    arguments: dict[str, Any]
    signature: str | None = None  # Gemini thought_signature (base64), echoed back next turn


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class LLMResult(BaseModel):
    text: str | None = None
    tool_calls: list[ToolCall] = []
    usage: Usage = Usage()
    latency_ms: int = 0
    backend: str = ""
    model: str = ""
    cached: bool = False


class QuotaExceeded(RuntimeError):
    """Raised when a live/record call would exceed the daily budget."""


class CacheMiss(RuntimeError):
    """Raised in replay mode when the response is not in the committed cache."""


class SchemaViolation(ValueError):
    """The model's final answer was not JSON matching the requested ``response_schema``.

    Raised by ``LLMClient.generate`` so callers can retry with the error in the prompt.
    """


# --- Backend protocol --------------------------------------------------------


class Backend(Protocol):
    name: str
    default_model: str

    def generate(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        response_schema: dict[str, Any] | None,
        temperature: float,
    ) -> tuple[str | None, list[ToolCall], Usage]: ...


class ClaudeBackend:
    """Anthropic backend via the anthropic SDK.

    With ``api_key`` it uses that key (the ``anthropic_api`` bring-your-own-key backend).
    Without one, a zero-arg client resolves the owner's local Claude Code / ``claude login``
    session (the ``claude_sdk`` backend, for local dev only).
    """

    name = "anthropic"
    default_model = "claude-sonnet-5"
    max_tokens = 4096

    def __init__(self, api_key: str | None = None) -> None:
        from anthropic import Anthropic  # lazy: only needed for live/record

        self._client = Anthropic(api_key=api_key) if api_key else Anthropic()

    def generate(self, model, messages, tools, response_schema, temperature):
        # A role=="system" message is hoisted to Anthropic's top-level system parameter, and
        # the Gemini-only ``signature`` key is stripped from tool_use blocks (Anthropic rejects
        # unknown keys).
        system = None
        convo: list[dict[str, Any]] = []
        for msg in messages:
            if msg["role"] == "system":
                system = msg["content"]
                continue
            content = msg["content"]
            if isinstance(content, list):
                content = [{k: v for k, v in part.items() if k != "signature"} for part in content]
            convo.append({"role": msg["role"], "content": content})

        kwargs: dict[str, Any] = {
            "model": model or self.default_model,
            "max_tokens": self.max_tokens,
            "messages": convo,
        }
        if system is not None:
            kwargs["system"] = system
        if tools:
            # Neutral tools are already {name, description, input_schema} — Anthropic's shape.
            kwargs["tools"] = tools
        if response_schema is not None:
            # Structured outputs: the final text block is JSON matching the schema.
            kwargs["output_config"] = {"format": {"type": "json_schema", "schema": response_schema}}
        # Sonnet 5 / Opus 4.8 reject non-default temperature (400), so it is omitted. Thinking
        # is disabled to keep the multi-turn tool loop simple and the record run deterministic.
        kwargs["thinking"] = {"type": "disabled"}

        response = self._client.messages.create(**kwargs)

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(
                    ToolCall(id=block.id, name=block.name, arguments=dict(block.input))
                )
        usage = Usage(
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        return ("\n".join(text_parts) if text_parts else None, tool_calls, usage)


def _run_coroutine(coro):
    """Run a coroutine to completion from synchronous code, even when the caller is itself
    inside a running event loop (an async agent calling the synchronous client): then it runs on
    a short-lived thread with its own loop, because asyncio.run() refuses a nested loop."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class ClaudeLoginBackend:
    """The owner's local Claude login, through the Claude Agent SDK (``pip install .[record]``).

    The Agent SDK runs its own agent loop and cannot hand a tool call back to us, so each turn
    is one SDK query with no tools: the conversation so far is written out as text, and when
    tools are offered the reply is a structured choice between calling one (returned as a
    ToolCall, exactly like the API backends) and the final answer (``response_schema``). Used
    to record eval answers with the owner's login; production uses ``anthropic_api``.
    """

    name = "claude_sdk"
    default_model = "claude-sonnet-5"

    def generate(self, model, messages, tools, response_schema, temperature):
        system, transcript = self._render(messages)
        schema = response_schema
        if tools:
            schema = {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["call_tool", "answer"]},
                    "tool_call": {
                        "anyOf": [
                            {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string", "enum": [t["name"] for t in tools]},
                                    "input": {"type": "object"},
                                },
                                "required": ["name", "input"],
                            },
                            {"type": "null"},
                        ]
                    },
                    "answer": {"anyOf": [response_schema or {"type": "string"}, {"type": "null"}]},
                },
                "required": ["action", "tool_call", "answer"],
            }
            listing = "\n".join(
                f"- {t['name']}: {t['description']} Input schema: {json.dumps(t['input_schema'])}"
                for t in tools
            )
            system = (
                f"{system}\n\nTools you can call (set action to call_tool and fill tool_call; "
                f"the result comes back in the next message):\n{listing}\n"
                "When you are done, set action to answer and fill answer."
            )
        reply, usage, model_id = _run_coroutine(self._query(model, system, transcript, schema))
        if tools and isinstance(reply, dict):
            if reply.get("action") == "call_tool" and reply.get("tool_call"):
                call = reply["tool_call"]
                digest = hashlib.sha256(json.dumps(call, sort_keys=True).encode()).hexdigest()
                return (
                    None,
                    [ToolCall(id=f"c{digest[:8]}", name=call["name"], arguments=call["input"])],
                    usage,
                )
            reply = reply.get("answer")
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return text, [], usage

    @staticmethod
    def _render(messages: list[dict[str, Any]]) -> tuple[str, str]:
        system, parts = "", []
        for msg in messages:
            content = msg["content"]
            if msg["role"] == "system":
                system = content
                continue
            if isinstance(content, str):
                who = "Your earlier reply" if msg["role"] == "assistant" else "User"
                parts.append(f"{who}:\n{content}")
                continue
            for block in content:
                if block["type"] == "text":
                    parts.append(block["text"])
                elif block["type"] == "tool_use":
                    parts.append(f"You called {block['name']} with {json.dumps(block['input'])}")
                elif block["type"] == "tool_result":
                    parts.append(f"The tool returned: {block['content']}")
        return system, "\n\n".join(parts)

    @staticmethod
    async def _query(model, system, prompt, schema):
        import tempfile

        from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, query

        options = ClaudeAgentOptions(
            model=model,
            system_prompt=system,
            tools=[],
            allowed_tools=[],
            setting_sources=[],
            max_turns=3,  # structured output may take an extra internal turn
            cwd=tempfile.gettempdir(),
            output_format={"type": "json_schema", "schema": schema} if schema else None,
        )
        result, structured, usage, model_id = None, None, Usage(), model
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, AssistantMessage) and message.model:
                model_id = message.model
            elif isinstance(message, ResultMessage):
                if message.is_error:
                    raise RuntimeError(
                        f"Claude login call failed: {message.result or message.errors}"
                    )
                result, structured = message.result, message.structured_output
                u = message.usage or {}
                usage = Usage(
                    input_tokens=int(u.get("input_tokens", 0))
                    + int(u.get("cache_read_input_tokens", 0))
                    + int(u.get("cache_creation_input_tokens", 0)),
                    output_tokens=int(u.get("output_tokens", 0)),
                )
        if schema:
            if structured is None:
                try:
                    structured = json.loads(result or "")
                except json.JSONDecodeError:
                    return result, usage, model_id  # not JSON: the schema check reports it
            return structured, usage, model_id
        return result, usage, model_id


def gemini_tools(tools: list[dict[str, Any]] | None) -> Any:
    """Translate neutral tools into Gemini function declarations."""
    from google.genai import types

    if not tools:
        return None
    declarations = [
        types.FunctionDeclaration(
            name=t["name"],
            description=t.get("description", ""),
            parameters_json_schema=t.get("input_schema") or {"type": "object", "properties": {}},
        )
        for t in tools
    ]
    return [types.Tool(function_declarations=declarations)]


def gemini_contents(messages: list[dict[str, Any]]) -> tuple[str | None, list[Any]]:
    """Translate neutral messages into (system_instruction, Gemini contents)."""
    from google.genai import types

    system: str | None = None
    contents: list[Any] = []
    id_to_name: dict[str, str] = {}

    for msg in messages:
        role, content = msg["role"], msg["content"]
        if role == "system":
            system = content if isinstance(content, str) else " ".join(content)
            continue
        if isinstance(content, str):
            gem_role = "model" if role == "assistant" else "user"
            contents.append(types.Content(role=gem_role, parts=[types.Part(text=content)]))
            continue

        parts = []
        for part in content:
            kind = part["type"]
            if kind == "text":
                parts.append(types.Part(text=part["text"]))
            elif kind == "tool_use":
                id_to_name[part["id"]] = part["name"]
                fc = types.Part(
                    function_call=types.FunctionCall(name=part["name"], args=part["input"])
                )
                if part.get("signature"):  # restore Gemini's thought_signature
                    fc.thought_signature = base64.b64decode(part["signature"])
                parts.append(fc)
            elif kind == "tool_result":
                name = id_to_name.get(part["tool_use_id"], part["tool_use_id"])
                try:
                    response = json.loads(part["content"])
                except (ValueError, TypeError):
                    response = {"result": part["content"]}
                if not isinstance(response, dict):
                    response = {"result": response}
                parts.append(types.Part.from_function_response(name=name, response=response))
        contents.append(types.Content(role="model" if role == "assistant" else "user", parts=parts))
    return system, contents


class GeminiBackend:
    """Free-tier Gemini backend over the google-genai SDK."""

    name = "gemini"
    default_model = "gemini-3.5-flash"

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key

    def generate(self, model, messages, tools, response_schema, temperature):
        from google import genai
        from google.genai import errors as genai_errors
        from google.genai import types

        client = genai.Client(api_key=self._api_key) if self._api_key else genai.Client()
        system, contents = gemini_contents(messages)
        json_output = (
            {"response_mime_type": "application/json", "response_json_schema": response_schema}
            if response_schema is not None
            else {}
        )
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=gemini_tools(tools),
            temperature=temperature,
            **json_output,
        )
        response = None
        for attempt in range(6):
            try:
                response = client.models.generate_content(
                    model=model or self.default_model, contents=contents, config=config
                )
                break
            except genai_errors.APIError as exc:
                code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                if code in (429, 503) and attempt < 5:
                    time.sleep(2**attempt)  # 1, 2, 4, 8, 16s backoff on overload/rate-limit
                    continue
                raise

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        candidate = response.candidates[0] if response.candidates else None
        if candidate and candidate.content and candidate.content.parts:
            for i, part in enumerate(candidate.content.parts):
                if getattr(part, "text", None):
                    text_parts.append(part.text)
                call = getattr(part, "function_call", None)
                if call:
                    raw_sig = getattr(part, "thought_signature", None)
                    sig = (
                        base64.b64encode(raw_sig).decode()
                        if isinstance(raw_sig, bytes | bytearray)
                        else raw_sig
                    )
                    tool_calls.append(
                        ToolCall(
                            id=f"g{i}",
                            name=call.name,
                            arguments=dict(call.args or {}),
                            signature=sig,
                        )
                    )
        usage_meta = response.usage_metadata
        usage = Usage(
            input_tokens=getattr(usage_meta, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage_meta, "candidates_token_count", 0) or 0,
        )
        return ("\n".join(text_parts) if text_parts else None, tool_calls, usage)


_LLM_CALLS_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  backend TEXT NOT NULL,
  model TEXT NOT NULL,
  latency_ms INTEGER,
  input_tokens INTEGER,
  output_tokens INTEGER,
  cached INTEGER NOT NULL,
  error TEXT,
  run_id TEXT
);
CREATE INDEX IF NOT EXISTS llm_calls_ts ON llm_calls (ts);
"""


def _check_schema(result: LLMResult, response_schema: dict[str, Any] | None) -> LLMResult:
    """Enforce ``response_schema`` on a final answer (one with no tool calls).

    The backends ask the model for schema-shaped JSON, but a model can still return something
    else (an empty reply, a refusal, truncated output). Validating here means callers either get
    JSON that matches the schema or a ``SchemaViolation`` they can retry on.
    """
    if response_schema is None or result.tool_calls:
        return result
    import jsonschema

    try:
        jsonschema.validate(json.loads(result.text or ""), response_schema)
    except json.JSONDecodeError as exc:
        raise SchemaViolation(f"answer is not valid JSON: {exc}") from exc
    except jsonschema.ValidationError as exc:
        raise SchemaViolation(f"answer does not match the schema: {exc.message}") from exc
    return result


class LLMClient:
    """Neutral entry point with caching, quota guard, fallback, and a call log."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        db_path: str | Path | None = None,
        cache_dir: str | Path | None = None,
        run_id: str | None = None,
        backend: Backend | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self.db_path = Path(db_path or self.settings.llm_calls_db)
        self.cache_dir = Path(cache_dir or self.settings.llm_cache_dir)
        self.run_id = run_id
        self._backend_override = backend  # used by tests
        self._init_db()

    # --- backends ---
    def _make_backend(self, name: str) -> Backend:
        if self._backend_override is not None:
            return self._backend_override
        if name == "claude_sdk":
            return ClaudeLoginBackend()  # local login through the Agent SDK
        if name == "anthropic_api":
            return ClaudeBackend(api_key=self.settings.anthropic_api_key)
        if name == "gemini":
            return GeminiBackend(api_key=self.settings.gemini_api_key)
        raise ValueError(f"unknown backend {name!r}")

    # --- cache ---
    def _cache_key(self, model, messages, tools, response_schema, temperature) -> str:
        payload = json.dumps(
            {
                "model": model,
                "messages": messages,
                "tools": tools,
                "response_schema": response_schema,
                "temperature": temperature,
            },
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, key: str) -> LLMResult | None:
        path = self._cache_path(key)
        if not path.exists():
            return None
        return LLMResult.model_validate_json(path.read_text())

    def _write_cache(self, key: str, result: LLMResult) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        # Write then rename, so an interrupted write never leaves a half file to replay.
        tmp = self._cache_path(key).with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(result.model_dump_json(indent=2))
        os.replace(tmp, self._cache_path(key))

    # --- quota + call log (llm_calls lives in its own SQLite file) ---
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA busy_timeout = 5000")  # wait for the lock instead of erroring
        return conn

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")  # persists: readers don't block writers
            conn.executescript(_LLM_CALLS_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def calls_today(self) -> int:
        """Public: number of non-cached model calls logged today (UTC)."""
        return self._calls_today()

    def _calls_today(self) -> int:
        today = datetime.now(UTC).date().isoformat()
        conn = self._connect()
        try:
            (count,) = conn.execute(
                # Failed calls are logged but not counted: the budget is for billed replies.
                "SELECT COUNT(*) FROM llm_calls"
                " WHERE cached = 0 AND error IS NULL AND substr(ts, 1, 10) = ?",
                (today,),
            ).fetchone()
        finally:
            conn.close()
        return count

    def _log_call(self, result: LLMResult, error: str | None) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO llm_calls
                  (ts, backend, model, latency_ms, input_tokens, output_tokens,
                   cached, error, run_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(UTC).isoformat(),
                    result.backend,
                    result.model,
                    result.latency_ms,
                    result.usage.input_tokens,
                    result.usage.output_tokens,
                    int(result.cached),
                    error,
                    self.run_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    # --- main entry point ---
    def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        model: str | None = None,
    ) -> LLMResult:
        backend_name = self.settings.llm_backend
        resolved_model = model or self._default_model_for(backend_name)
        key = self._cache_key(resolved_model, messages, tools, response_schema, temperature)

        # replay: cache only
        if self.settings.llm_mode == "replay":
            cached = self._read_cache(key)
            if cached is None:
                raise CacheMiss(
                    f"cache miss for {key[:12]}... in replay mode; re-record with LLM_MODE=record"
                )
            cached.cached = True
            self._log_call(cached, error=None)
            return _check_schema(cached, response_schema)

        # A warm cache short-circuits record (a recording can resume). Live never uses it: a
        # retry after a failed answer must reach the model, not replay the same failed reply.
        cached = self._read_cache(key) if self.settings.llm_mode == "record" else None
        if cached is not None:
            cached.cached = True
            self._log_call(cached, error=None)
            return _check_schema(cached, response_schema)

        # live/record: a real model call, subject to the daily budget
        if self._calls_today() >= self.settings.daily_llm_budget:
            raise QuotaExceeded(
                f"daily LLM budget of {self.settings.daily_llm_budget} reached; "
                "raise DAILY_LLM_BUDGET or wait until tomorrow (UTC)"
            )

        started = time.monotonic()
        try:
            result = self._call_with_fallback(
                backend_name, resolved_model, messages, tools, response_schema, temperature
            )
        except Exception as exc:
            failed = LLMResult(
                text=None,
                tool_calls=[],
                usage=Usage(input_tokens=0, output_tokens=0),
                latency_ms=int((time.monotonic() - started) * 1000),
                backend=backend_name,
                model=resolved_model,
                cached=False,
            )
            self._log_call(failed, error=f"{type(exc).__name__}: {exc}"[:500])
            raise
        if result.model != resolved_model:
            # A fallback reply is filed under the model that wrote it, so a later replay of the
            # Claude request never serves Gemini's answer as Claude's.
            key = self._cache_key(result.model, messages, tools, response_schema, temperature)
        if self.settings.llm_mode == "record":
            self._write_cache(key, result)
        self._log_call(result, error=None)
        return _check_schema(result, response_schema)

    def _default_model_for(self, backend_name: str) -> str:
        return "gemini-3.5-flash" if backend_name == "gemini" else "claude-sonnet-5"

    _FALLS_BACK_TO_GEMINI = {"claude_sdk", "anthropic_api"}

    def _call_with_fallback(
        self, backend_name, model, messages, tools, response_schema, temperature
    ) -> LLMResult:
        started = time.monotonic()
        try:
            backend = self._make_backend(backend_name)
            text, tool_calls, usage = backend.generate(
                model, messages, tools, response_schema, temperature
            )
        except Exception as exc:
            # Fallback: a Claude backend (login or keyed) -> gemini, once, and only when a Gemini
            # key is configured. Otherwise, or if Gemini fails too, the original Claude error is
            # raised, so the real cause (bad key, no credit, outage) is what gets reported.
            if backend_name not in self._FALLS_BACK_TO_GEMINI or self._backend_override is not None:
                raise
            if not self.settings.gemini_api_key:
                logger.warning(
                    "%s call failed (%s); no GEMINI_API_KEY set, so no fallback",
                    backend_name,
                    exc,
                )
                raise
            logger.warning("%s call failed (%s); falling back to gemini", backend_name, exc)
            try:
                fb = self._make_backend("gemini")
                fb_started = time.monotonic()
                # Gemini runs its own model; passing the Claude model name made it 404.
                text, tool_calls, usage = fb.generate(
                    fb.default_model, messages, tools, response_schema, temperature
                )
            except Exception as fb_exc:
                exc.add_note(f"gemini fallback also failed: {fb_exc}")
                raise exc from fb_exc
            else:
                return LLMResult(
                    text=text,
                    tool_calls=tool_calls,
                    usage=usage,
                    latency_ms=int((time.monotonic() - fb_started) * 1000),
                    backend="gemini",
                    model=fb.default_model,
                    cached=False,
                )
        return LLMResult(
            text=text,
            tool_calls=tool_calls,
            usage=usage,
            latency_ms=int((time.monotonic() - started) * 1000),
            backend=backend_name,
            model=model,
            cached=False,
        )
