"""response_schema is sent to each backend and enforced on the final answer (no network)."""

import types as pytypes

import pytest

from secqa.config import Settings
from secqa.llm_client import (
    ClaudeBackend,
    GeminiBackend,
    LLMClient,
    SchemaViolation,
    ToolCall,
    Usage,
)

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "citations": {"type": "array"}},
    "required": ["answer", "citations"],
    "additionalProperties": False,
}
MESSAGES = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "q"}]


class TextBackend:
    """Returns a fixed final answer, recording the schema it was given."""

    name = "claude_sdk"
    default_model = "fake"

    def __init__(self, text, tool_calls=None):
        self.text, self.tool_calls, self.schemas = text, tool_calls or [], []

    def generate(self, model, messages, tools, response_schema, temperature):
        self.schemas.append(response_schema)
        return (self.text, self.tool_calls, Usage(input_tokens=1, output_tokens=1))


def client_with(tmp_path, backend):
    settings = Settings(llm_backend="claude_sdk", llm_mode="record", daily_llm_budget=50)
    return LLMClient(
        settings, db_path=tmp_path / "a.sqlite", cache_dir=tmp_path / "c", backend=backend
    )


@pytest.mark.unit
def test_matching_json_passes_and_the_schema_reaches_the_backend(tmp_path):
    backend = TextBackend('{"answer": "Rock", "citations": [1]}')
    result = client_with(tmp_path, backend).generate(MESSAGES, response_schema=SCHEMA)
    assert result.text == '{"answer": "Rock", "citations": [1]}'
    assert backend.schemas == [SCHEMA]


@pytest.mark.unit
@pytest.mark.parametrize(
    "text, reason",
    [
        ("Rock is the answer.", "not valid JSON"),
        (None, "not valid JSON"),
        ('{"answer": "Rock"}', "does not match"),  # missing required field
        ('{"answer": "Rock", "citations": [], "extra": 1}', "does not match"),
    ],
)
def test_non_matching_answers_raise_schema_violation(tmp_path, text, reason):
    client = client_with(tmp_path, TextBackend(text))
    with pytest.raises(SchemaViolation, match=reason):
        client.generate(MESSAGES, response_schema=SCHEMA)


@pytest.mark.unit
def test_a_violation_is_raised_again_on_a_cache_hit(tmp_path):
    client = client_with(tmp_path, TextBackend("not json"))
    for _ in range(2):  # live, then from the cache: replay reproduces the same failure
        with pytest.raises(SchemaViolation):
            client.generate(MESSAGES, response_schema=SCHEMA)


@pytest.mark.unit
def test_tool_call_turns_are_not_checked(tmp_path):
    # mid-loop turns ask for a tool (e.g. calculate); only the final answer must match
    call = ToolCall(name="calculate", arguments={"op": "ratio", "a": 1, "b": 2})
    result = client_with(tmp_path, TextBackend(None, [call])).generate(
        MESSAGES, response_schema=SCHEMA
    )
    assert result.tool_calls == [call]


@pytest.mark.unit
def test_no_schema_means_no_check(tmp_path):
    result = client_with(tmp_path, TextBackend("plain text")).generate(MESSAGES)
    assert result.text == "plain text"


@pytest.mark.unit
def test_claude_backend_sends_structured_output_config():
    sent = []

    def create(**kwargs):
        sent.append(kwargs)
        block = pytypes.SimpleNamespace(type="text", text="{}")
        usage = pytypes.SimpleNamespace(input_tokens=1, output_tokens=1)
        return pytypes.SimpleNamespace(content=[block], usage=usage)

    backend = ClaudeBackend(api_key="sk-test")
    backend._client = pytypes.SimpleNamespace(messages=pytypes.SimpleNamespace(create=create))
    backend.generate(None, MESSAGES, None, SCHEMA, 0.0)
    backend.generate(None, MESSAGES, None, None, 0.0)
    assert sent[0]["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert "output_config" not in sent[1]


@pytest.mark.unit
def test_gemini_backend_requests_json_with_the_schema(monkeypatch):
    from google import genai

    configs = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            configs.append(config)
            return pytypes.SimpleNamespace(candidates=[], usage_metadata=None)

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = FakeModels()

    monkeypatch.setattr(genai, "Client", FakeClient)
    GeminiBackend(api_key="g-test").generate("gemini-3.5-flash", MESSAGES, None, SCHEMA, 0.0)
    GeminiBackend(api_key="g-test").generate("gemini-3.5-flash", MESSAGES, None, None, 0.0)
    assert configs[0].response_mime_type == "application/json"
    assert configs[0].response_json_schema == SCHEMA
    assert configs[1].response_mime_type is None
