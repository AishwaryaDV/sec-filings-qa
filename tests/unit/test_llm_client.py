"""Cache / mode / quota / call-log logic, exercised with a fake backend (no network)."""

import sqlite3

import pytest

from secqa.config import Settings
from secqa.llm_client import CacheMiss, LLMClient, QuotaExceeded, ToolCall, Usage


class FakeBackend:
    name = "claude_sdk"
    default_model = "claude-opus-4-8"

    def __init__(self):
        self.calls = 0

    def generate(self, model, messages, tools, response_schema, temperature):
        self.calls += 1
        tool_calls = [ToolCall(name="run_query", arguments={"sql": "SELECT 1"})]
        return ("answer", tool_calls, Usage(input_tokens=10, output_tokens=5))


def make_client(tmp_path, backend, **settings_over):
    settings = Settings(llm_backend="claude_sdk", llm_mode="record", daily_llm_budget=200)
    for key, value in settings_over.items():
        setattr(settings, key, value)
    return LLMClient(
        settings,
        db_path=tmp_path / "audit.sqlite",
        cache_dir=tmp_path / "llm_cache",
        backend=backend,
    )


MESSAGES = [{"role": "user", "content": "How many tracks?"}]


@pytest.mark.unit
def test_record_then_cache_hit(tmp_path):
    backend = FakeBackend()
    client = make_client(tmp_path, backend, llm_mode="record")

    first = client.generate(MESSAGES)
    assert first.cached is False
    assert first.text == "answer"
    assert first.tool_calls[0].name == "run_query"
    assert backend.calls == 1

    # identical request is served from cache; the backend is not called again
    second = client.generate(MESSAGES)
    assert second.cached is True
    assert backend.calls == 1


@pytest.mark.unit
def test_replay_miss_raises(tmp_path):
    client = make_client(tmp_path, FakeBackend(), llm_mode="replay")
    with pytest.raises(CacheMiss, match="re-record"):
        client.generate(MESSAGES)


@pytest.mark.unit
def test_replay_hit_after_record(tmp_path):
    backend = FakeBackend()
    recorder = make_client(tmp_path, backend, llm_mode="record")
    recorder.generate(MESSAGES)

    replayer = make_client(tmp_path, backend, llm_mode="replay")
    result = replayer.generate(MESSAGES)
    assert result.cached is True
    assert backend.calls == 1  # replay did not call the backend


@pytest.mark.unit
def test_quota_guard(tmp_path):
    backend = FakeBackend()
    client = make_client(tmp_path, backend, llm_mode="record", daily_llm_budget=1)
    client.generate([{"role": "user", "content": "q1"}])  # 1st real call
    with pytest.raises(QuotaExceeded, match="budget"):
        client.generate([{"role": "user", "content": "q2"}])  # 2nd would exceed


@pytest.mark.unit
def test_every_call_logged(tmp_path):
    backend = FakeBackend()
    client = make_client(tmp_path, backend, llm_mode="record")
    client.generate(MESSAGES)  # real call -> cached=0
    client.generate(MESSAGES)  # cache hit -> cached=1

    conn = sqlite3.connect(tmp_path / "audit.sqlite")
    rows = conn.execute("SELECT backend, cached FROM llm_calls ORDER BY id").fetchall()
    conn.close()
    assert len(rows) == 2
    assert rows[0] == ("claude_sdk", 0)
    assert rows[1] == ("claude_sdk", 1)


@pytest.mark.unit
def test_anthropic_api_backend_selection(tmp_path):
    from secqa.llm_client import ClaudeBackend

    settings = Settings(llm_backend="anthropic_api", anthropic_api_key="sk-test", llm_mode="record")
    client = LLMClient(
        settings, db_path=tmp_path / "audit.sqlite", cache_dir=tmp_path / "llm_cache"
    )
    assert isinstance(client._make_backend("anthropic_api"), ClaudeBackend)
    assert client._default_model_for("anthropic_api") == "claude-sonnet-5"
    assert "anthropic_api" in client._FALLS_BACK_TO_GEMINI


@pytest.mark.unit
def test_anthropic_api_falls_back_to_gemini(tmp_path, monkeypatch):
    settings = Settings(
        llm_backend="anthropic_api",
        anthropic_api_key="sk-test",
        gemini_api_key="g-test",
        llm_mode="record",
    )
    client = LLMClient(
        settings, db_path=tmp_path / "audit.sqlite", cache_dir=tmp_path / "llm_cache"
    )

    class Raising:
        def generate(self, *args):
            raise RuntimeError("anthropic down / bad key")

    models_asked = []

    class FakeGemini:
        default_model = "gemini-3.5-flash"

        def generate(self, model, *args):
            models_asked.append(model)
            return ("fallback answer", [], Usage(input_tokens=1, output_tokens=1))

    monkeypatch.setattr(
        client, "_make_backend", lambda name: FakeGemini() if name == "gemini" else Raising()
    )

    result = client.generate(MESSAGES)
    assert result.backend == "gemini"
    assert result.text == "fallback answer"
    # the fallback must ask Gemini for a Gemini model, not the Claude one (a live call 404'd)
    assert models_asked == ["gemini-3.5-flash"]

    # Gemini's reply is cached under Gemini's model, never under the Claude request's key.
    claude_key = client._cache_key("claude-sonnet-5", MESSAGES, None, None, 0.0)
    gemini_key = client._cache_key("gemini-3.5-flash", MESSAGES, None, None, 0.0)
    assert client._read_cache(claude_key) is None
    assert client._read_cache(gemini_key).backend == "gemini"
    replayer = LLMClient(
        Settings(llm_backend="anthropic_api", llm_mode="replay"),
        db_path=tmp_path / "audit.sqlite",
        cache_dir=tmp_path / "llm_cache",
    )
    with pytest.raises(CacheMiss):
        replayer.generate(MESSAGES)


class _AnthropicDown:
    def generate(self, *args):
        raise RuntimeError("Your credit balance is too low to access the Anthropic API")


@pytest.mark.unit
def test_no_gemini_key_skips_fallback_and_raises_the_real_error(tmp_path, monkeypatch):
    # The live smoke test hit exactly this: no Anthropic credit and no Gemini key used to
    # surface as a confusing "No API key was provided" error from the Gemini client.
    settings = Settings(
        _env_file=None,
        llm_backend="anthropic_api",
        anthropic_api_key="sk-test",
        gemini_api_key=None,
        llm_mode="record",
    )
    client = LLMClient(
        settings, db_path=tmp_path / "audit.sqlite", cache_dir=tmp_path / "llm_cache"
    )
    built = []

    def make(name):
        built.append(name)
        return _AnthropicDown()

    monkeypatch.setattr(client, "_make_backend", make)
    with pytest.raises(RuntimeError, match="credit balance is too low"):
        client.generate(MESSAGES)
    assert built == ["anthropic_api"]  # gemini was never tried


@pytest.mark.unit
def test_failed_fallback_still_raises_the_original_error(tmp_path, monkeypatch):
    settings = Settings(
        llm_backend="anthropic_api",
        anthropic_api_key="sk-test",
        gemini_api_key="g-test",
        llm_mode="record",
    )
    client = LLMClient(
        settings, db_path=tmp_path / "audit.sqlite", cache_dir=tmp_path / "llm_cache"
    )

    class GeminiDown:
        default_model = "gemini-3.5-flash"

        def generate(self, *args):
            raise RuntimeError("gemini quota exceeded")

    monkeypatch.setattr(
        client,
        "_make_backend",
        lambda name: GeminiDown() if name == "gemini" else _AnthropicDown(),
    )
    with pytest.raises(RuntimeError, match="credit balance is too low") as info:
        client.generate(MESSAGES)
    assert any("gemini quota exceeded" in note for note in info.value.__notes__)


@pytest.mark.unit
def test_call_log_defaults_to_the_configured_file(tmp_path):
    settings = Settings(
        _env_file=None, llm_mode="record", llm_calls_db=str(tmp_path / "calls.sqlite")
    )
    client = LLMClient(settings, cache_dir=tmp_path / "llm_cache", backend=FakeBackend())
    client.generate(MESSAGES)
    rows = sqlite3.connect(tmp_path / "calls.sqlite").execute("SELECT count(*) FROM llm_calls")
    assert rows.fetchone()[0] == 1


@pytest.mark.unit
def test_live_mode_calls_the_model_every_time_and_writes_no_cache(tmp_path):
    # The deployed API runs live: a retry after a failed answer must reach the model again.
    backend = FakeBackend()
    client = make_client(tmp_path, backend, llm_mode="live")
    client.generate(MESSAGES)
    second = client.generate(MESSAGES)
    assert backend.calls == 2 and second.cached is False
    assert not (tmp_path / "llm_cache").exists()


@pytest.mark.unit
def test_a_failed_call_is_logged_with_its_error_and_not_counted_in_the_budget(tmp_path):
    class Down:
        def generate(self, *args):
            raise RuntimeError("overloaded")

    client = make_client(tmp_path, Down(), llm_mode="live", daily_llm_budget=1)
    with pytest.raises(RuntimeError, match="overloaded"):
        client.generate(MESSAGES)
    rows = sqlite3.connect(tmp_path / "audit.sqlite").execute("SELECT cached, error FROM llm_calls")
    assert rows.fetchall() == [(0, "RuntimeError: overloaded")]
    assert client.calls_today() == 0


@pytest.mark.unit
def test_cache_dir_defaults_to_the_configured_folder(tmp_path):
    settings = Settings(_env_file=None, llm_cache_dir=str(tmp_path / "replies"))
    client = LLMClient(settings, db_path=tmp_path / "audit.sqlite")
    assert client.cache_dir == tmp_path / "replies"
