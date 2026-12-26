"""Asks a language model for an answer in a fixed JSON shape.

Works with any service that offers the OpenAI-style chat API.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.client import HTTPException

TRIES = 6
# Seconds for one answer. A model that thinks for longer can need two minutes, but now
# and then a service doesn't answer at all.
TIME_LIMIT = 180
_LONGEST_WAIT = 90


class ModelError(Exception):
    """The model gave no usable answer, which says nothing about the bug."""


@dataclass(frozen=True)
class Model:
    name: str
    base_url: str
    key: str = field(repr=False)

    def ask(self, messages: list[dict], schema: dict, tries: int = TRIES) -> dict:
        """Return the model's answer to a conversation, as JSON of a given shape."""
        body = {
            "model": self.name,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        }
        for attempt in range(tries):
            wait = 5 * 2**attempt
            try:
                choice = self._post(body)["choices"][0]
                return json.loads(choice["message"]["content"])
            except urllib.error.HTTPError as error:
                reply = error.read().decode(errors="replace")
                problem = f"{error.code} {_explanation(reply) or error.reason}"
                # The same request can work later if the service is busy or a short
                # limit was reached.
                busy = error.code == 429 or error.code >= 500
                if not busy or "PerDay" in reply:
                    break
                wait = _requested_wait(reply) or wait
            except (
                OSError,
                HTTPException,
                LookupError,
                TypeError,
                ValueError,
            ) as error:
                # The connection failed, or the answer was cut off or empty.
                problem = f"{type(error).__name__}: {error}"
            if wait > _LONGEST_WAIT or attempt == tries - 1:
                break
            time.sleep(wait)
        raise ModelError(f"No answer from {self.name}: {problem}")

    def _post(self, body: dict) -> dict:
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/chat/completions",
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.key}",
                "Content-Type": "application/json",
                "User-Agent": "bugcheck",
            },
        )
        with urllib.request.urlopen(request, timeout=TIME_LIMIT) as response:
            return json.load(response)


def _explanation(reply: str) -> str:
    """The first sentence of a service's error message, or of the whole reply."""
    found = re.search(r'"(?:message|error)":\s*"((?:[^"\\]|\\.)*)"', reply)
    text = found[1].replace("\\n", " ").replace('\\"', '"') if found else reply
    return re.split(r"(?<=[.!])\s", " ".join(text.split()))[0][:300]


def _requested_wait(reply: str) -> float | None:
    """The wait that a limit error asks for, as in `"retryDelay": "17s"`."""
    found = re.search(r'"retryDelay":\s*"([\d.]+)s"', reply)
    return float(found[1]) + 1 if found else None
