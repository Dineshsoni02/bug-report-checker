import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest


@dataclass
class Service:
    """A local stand-in for a model service. It sends prepared replies.

    A reply that is given as bytes breaks off in the middle, and None never comes.
    """

    url: str = ""
    replies: list = field(default_factory=list)
    requests: list = field(default_factory=list)


@pytest.fixture
def service():
    service = Service()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            body = json.loads(self.rfile.read(size))
            service.requests.append((self.path, self.headers, body))
            status, reply = service.replies.pop(0)
            if reply is None:
                threading.Event().wait(0.3)
                return
            breaks_off = isinstance(reply, bytes)
            text = reply if breaks_off else json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(text) + breaks_off))
            self.end_headers()
            self.wfile.write(text)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    # The short interval lets the server stop at once when a test is over.
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    service.url = f"http://127.0.0.1:{server.server_port}"
    yield service
    server.shutdown()
