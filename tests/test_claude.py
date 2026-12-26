import sys

import pytest

from bugcheck.claude import Claude
from bugcheck.model import ModelError

pytest.importorskip("anthropic")

SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
MESSAGES = [
    {"role": "system", "content": "You write scripts."},
    {"role": "user", "content": "Write one."},
    {"role": "assistant", "content": "{}"},
    {"role": "user", "content": "Correct it."},
]


def reply(*texts: str, stop_reason: str = "end_turn") -> tuple[int, dict]:
    thinking = {"type": "thinking", "thinking": "", "signature": "s"}
    return 200, {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-test",
        "content": [thinking, *({"type": "text", "text": text} for text in texts)],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def failure(status: int, kind: str, message: str) -> tuple[int, dict]:
    return status, {"type": "error", "error": {"type": kind, "message": message}}


@pytest.fixture
def claude(service, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", service.url)
    return Claude("claude-test", "secret-key")


def test_question_and_answer(service, claude):
    service.replies.append(reply('{"result": "script"}'))

    assert claude.ask(MESSAGES, SCHEMA) == {"result": "script"}
    path, headers, body = service.requests[0]
    assert path.startswith("/v1/messages")
    assert "secret-key" in str(headers)
    assert body["system"] == "You write scripts."
    assert body["messages"] == MESSAGES[1:]
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        (reply(stop_reason="refusal"), "refusal"),
        (reply('{"cut', stop_reason="max_tokens"), "max_tokens"),
        (reply("{}", stop_reason="schema_enforcement_failed"), "schema_enforcement"),
        (failure(401, "authentication_error", "invalid key"), "invalid key"),
        (failure(400, "invalid_request_error", "balance is too low"), "balance"),
        (failure(529, "overloaded_error", "Overloaded"), "Overloaded"),
    ],
)
def test_failure_lets_the_next_model_take_over(service, claude, problem, reason):
    service.replies.append(problem)

    with pytest.raises(ModelError, match=reason) as raised:
        claude.ask(MESSAGES, SCHEMA, tries=1)
    assert "No answer from claude-test" in str(raised.value)
    assert "secret-key" not in str(raised.value)


def test_missing_package_is_explained(claude, monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)

    with pytest.raises(ModelError, match="needs the `anthropic` package"):
        claude.ask(MESSAGES, SCHEMA)


def test_key_is_not_shown_when_a_model_is_printed(claude):
    assert "secret-key" not in repr(claude)
