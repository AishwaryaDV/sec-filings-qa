import pytest

from secqa.calc import CALCULATE_TOOL
from secqa.llm_client import ClaudeLoginBackend, Usage

pytestmark = pytest.mark.unit

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


def test_conversation_is_written_out_as_text():
    system, transcript = ClaudeLoginBackend._render(
        [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "How much?"},
            {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": "t", "name": "calculate", "input": {"a": 1}}
                ],
            },
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "t", "content": "2"}],
            },
            {"role": "assistant", "content": "{bad json}"},
        ]
    )
    assert system == "rules"
    assert transcript.split("\n\n") == [
        "User:\nHow much?",
        'You called calculate with {"a": 1}',
        "The tool returned: 2",
        "Your earlier reply:\n{bad json}",
    ]


def fake_query(reply):
    async def _query(model, system, prompt, schema):
        _query.seen = (system, schema)
        return reply, Usage(input_tokens=5, output_tokens=1), model

    return staticmethod(_query)


def test_a_tool_choice_comes_back_as_a_tool_call(monkeypatch):
    call = {"name": "calculate", "input": {"op": "ratio", "a": 1, "b": 2}}
    monkeypatch.setattr(
        ClaudeLoginBackend, "_query", fake_query({"action": "call_tool", "tool_call": call})
    )
    text, calls, _ = ClaudeLoginBackend().generate("m", [], [CALCULATE_TOOL], SCHEMA, 0)
    assert text is None and calls[0].name == "calculate" and calls[0].arguments["b"] == 2
    system, schema = ClaudeLoginBackend._query.seen
    assert "calculate" in system and schema["properties"]["answer"]["anyOf"][0] == SCHEMA


def test_a_final_answer_comes_back_as_json_text(monkeypatch):
    reply = {"action": "answer", "tool_call": None, "answer": {"answer": "4.7% [1]"}}
    monkeypatch.setattr(ClaudeLoginBackend, "_query", fake_query(reply))
    text, calls, _ = ClaudeLoginBackend().generate("m", [], [CALCULATE_TOOL], SCHEMA, 0)
    assert calls == [] and text == '{"answer": "4.7% [1]"}'


def test_without_tools_the_schema_is_used_directly(monkeypatch):
    monkeypatch.setattr(ClaudeLoginBackend, "_query", fake_query({"answer": "x"}))
    text, calls, _ = ClaudeLoginBackend().generate("m", [], None, SCHEMA, 0)
    assert text == '{"answer": "x"}' and ClaudeLoginBackend._query.seen[1] == SCHEMA


async def test_works_when_called_from_inside_a_running_event_loop(monkeypatch):
    monkeypatch.setattr(ClaudeLoginBackend, "_query", fake_query({"answer": "x"}))
    text, _, _ = ClaudeLoginBackend().generate("m", [], None, SCHEMA, 0)  # loop is running here
    assert text == '{"answer": "x"}'
