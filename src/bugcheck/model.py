"""Asks a language model for an answer in a fixed JSON shape.

Works with any service that offers the OpenAI-style chat API.
"""

from __future__ import annotations

import json
import os
import re
import time
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

# The service is busy or a limit was reached, so the same request can work later.
_TRY_LATER = {429, 500, 502, 503, 504}
_TRIES = 6
_LONGEST_WAIT = 90


class ModelError(Exception):
    """The model gave no usable answer, which says nothing about the bug."""


@dataclass(frozen=True)
class Model:
    name: str
    base_url: str
    key: str = field(repr=False)

    def ask(self, messages: list[dict], schema: dict) -> dict:
        """Return the model's answer to a conversation, as JSON of a given shape."""
        body = {
            "model": self.name,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        }
        for attempt in range(_TRIES):
            wait = 5 * 2**attempt
            try:
                choice = self._post(body)["choices"][0]
                return json.loads(choice["message"]["content"])
            except urllib.error.HTTPError as error:
                problem = f"{error.code} {error.read().decode(errors='replace')}"
                if error.code not in _TRY_LATER or "PerDay" in problem:
                    break
                wait = _requested_wait(problem) or wait
            except (OSError, KeyError, IndexError, TypeError, ValueError) as error:
                # The connection failed, or the answer was cut off or empty.
                problem = f"{type(error).__name__}: {error}"
            if wait > _LONGEST_WAIT or attempt == _TRIES - 1:
                break
            time.sleep(wait)
        raise ModelError(f"No answer from {self.name}: {problem[:600]}")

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
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.load(response)


def load_model(settings: Path) -> Model | None:
    """Read the [model] entry in bugcheck.toml, or None if there is no key."""
    entry = tomllib.loads(settings.read_text("utf-8")) if settings.exists() else {}
    entry = entry.get("model", {})
    key = os.environ.get(entry.get("key_variable", ""))
    return Model(entry["name"], entry["base_url"], key) if key else None


def _requested_wait(problem: str) -> float | None:
    """The wait that a limit error asks for, as in `"retryDelay": "17s"`."""
    found = re.search(r'"retryDelay":\s*"([\d.]+)s"', problem)
    return float(found[1]) + 1 if found else None
