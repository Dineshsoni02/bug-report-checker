import pytest

from bugcheck import model as model_module
from bugcheck.model import Model, ModelError

BUSY = (503, {"error": {"message": "high demand"}})
OVERLOADED = (529, {"error": {"message": "overloaded"}})
WAIT_A_MOMENT = (429, {"error": {"details": [{"retryDelay": "7s"}]}})
DAILY_LIMIT = (429, {"error": {"details": [{"quotaId": "RequestsPerDay"}]}})
LONG_WAIT = (429, {"error": {"details": [{"retryDelay": "65513s"}]}})
BROKEN_OFF = (200, b'{"choices": [')
WRONG_KEY = (401, {"error": {"message": "invalid key"}})
NO_CREDIT = (403, {"code": "forbidden", "error": "No credits left. Buy more."})


def reply(content: str) -> tuple[int, dict]:
    return 200, {"choices": [{"message": {"content": content}}]}


@pytest.fixture
def waits(monkeypatch):
    seconds = []
    monkeypatch.setattr(model_module.time, "sleep", seconds.append)
    return seconds


@pytest.fixture
def model(service, waits):
    return Model("test-model", f"{service.url}/v1/", "secret-key")


def test_question_and_answer(service, model):
    service.replies.append(reply('{"result": "script"}'))
    messages = [{"role": "user", "content": "Hello"}]

    assert model.ask(messages, {"type": "object"}) == {"result": "script"}
    path, headers, body = service.requests[0]
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer secret-key"
    assert (body["model"], body["messages"]) == ("test-model", messages)
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}


def test_tries_again_after_problems_that_can_pass(service, model, waits):
    service.replies += [BUSY, WAIT_A_MOMENT, reply('{"cut off'), OVERLOADED]
    service.replies += [BROKEN_OFF, reply("{}")]

    assert model.ask([], {}) == {}
    assert waits == [5, 8, 20, 40, 80]


def test_does_not_wait_forever_for_an_answer(service, model, waits, monkeypatch):
    monkeypatch.setattr(model_module, "TIME_LIMIT", 0.1)
    service.replies.append((200, None))

    with pytest.raises(ModelError, match="TimeoutError: timed out"):
        model.ask([], {}, tries=1)


def test_number_of_tries_can_be_limited(service, model, waits):
    service.replies += [BUSY, BUSY]

    with pytest.raises(ModelError, match="No answer from test-model: 503 high demand"):
        model.ask([], {}, tries=2)
    assert waits == [5]


@pytest.mark.parametrize("problem", [DAILY_LIMIT, LONG_WAIT, WRONG_KEY, NO_CREDIT])
def test_gives_up_when_waiting_does_not_help(service, model, waits, problem):
    service.replies.append(problem)

    with pytest.raises(ModelError) as raised:
        model.ask([], {})
    assert waits == []
    assert "secret-key" not in str(raised.value)


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        (WRONG_KEY, "401 invalid key"),
        (NO_CREDIT, "403 No credits left."),
        ((404, {"detail": "Not Found"}), '404 {"detail": "Not Found"}'),
    ],
)
def test_error_gives_the_reason_in_one_sentence(service, model, problem, reason):
    service.replies.append(problem)

    with pytest.raises(ModelError) as raised:
        model.ask([], {})
    assert str(raised.value) == f"No answer from test-model: {reason}"


def test_key_is_not_shown_when_a_model_is_printed():
    assert "secret-key" not in repr(
        Model("test-model", "http://localhost", "secret-key")
    )
