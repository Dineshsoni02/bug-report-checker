import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from bugcheck import model as model_module
from bugcheck.model import Model, ModelError, load_model

BUSY = (503, {"error": {"message": "high demand"}})
WAIT_A_MOMENT = (429, {"error": {"details": [{"retryDelay": "7s"}]}})
DAILY_LIMIT = (429, {"error": {"details": [{"quotaId": "RequestsPerDay"}]}})
WRONG_KEY = (401, {"error": {"message": "invalid key"}})


def reply(content: str) -> tuple[int, dict]:
    return 200, {"choices": [{"message": {"content": content}}]}


@pytest.fixture
def service(monkeypatch):
    """A local stand-in for the model service that sends prepared replies."""
    replies, requests, waits = [], [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            requests.append(
                (self.path, self.headers, json.loads(self.rfile.read(size)))
            )
            status, body = replies.pop(0)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(model_module.time, "sleep", waits.append)
    url = f"http://127.0.0.1:{server.server_port}/v1/"
    yield Model("test-model", url, "secret-key"), replies, requests, waits
    server.shutdown()


def test_question_and_answer(service):
    model, replies, requests, _ = service
    replies.append(reply('{"result": "script"}'))
    messages = [{"role": "user", "content": "Hello"}]

    assert model.ask(messages, {"type": "object"}) == {"result": "script"}
    path, headers, body = requests[0]
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer secret-key"
    assert (body["model"], body["messages"]) == ("test-model", messages)
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}


def test_tries_again_when_the_service_is_busy(service):
    model, replies, _, waits = service
    replies += [BUSY, WAIT_A_MOMENT, reply('{"cut off'), reply("{}")]

    assert model.ask([], {}) == {}
    assert waits == [5, 8, 20]


@pytest.mark.parametrize("problem", [DAILY_LIMIT, WRONG_KEY])
def test_gives_up_when_waiting_does_not_help(service, problem):
    model, replies, requests, _ = service
    replies.append(problem)

    with pytest.raises(ModelError) as raised:
        model.ask([], {})
    assert len(requests) == 1
    assert "secret-key" not in str(raised.value)


def test_key_is_not_shown_when_a_model_is_printed():
    assert "secret-key" not in repr(
        Model("test-model", "http://localhost", "secret-key")
    )


def test_settings(tmp_path, monkeypatch):
    settings = tmp_path / "bugcheck.toml"
    settings.write_text(
        '[model]\nname = "m"\nbase_url = "http://x"\nkey_variable = "TEST_KEY"\n'
    )
    monkeypatch.delenv("TEST_KEY", raising=False)
    assert load_model(settings) is None

    monkeypatch.setenv("TEST_KEY", "k")
    assert load_model(settings) == Model("m", "http://x", "k")
