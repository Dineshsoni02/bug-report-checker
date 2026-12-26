"""Puts several language models in line, so that one can take over from another."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterable
from pathlib import Path

from bugcheck.claude import Claude
from bugcheck.model import TRIES, Model, ModelError


class Pool:
    """Models in order of preference. When one fails, the next one takes over.

    The whole conversation goes along, so the next model carries on where the last
    one stopped. Make a new pool for every report: it doesn't ask a model again
    that has failed, and it remembers who answered.
    """

    def __init__(self, models: Iterable[Model | Claude]) -> None:
        self._waiting = list(models)
        self.answered: list[str] = []
        self.problems: list[str] = []

    @property
    def name(self) -> str:
        return " and ".join(self.answered)

    def ask(self, messages: list[dict], schema: dict) -> dict:
        """Return the first answer that a model gives, as JSON of a given shape."""
        while self._waiting:
            model, *others = self._waiting
            try:
                # Waiting for a busy model only pays off if there is no other one.
                answer = model.ask(messages, schema, tries=2 if others else TRIES)
            except ModelError as error:
                self.problems.append(str(error))
                self._waiting = others
                continue
            if model.name not in self.answered:
                self.answered.append(model.name)
            return answer
        raise ModelError(" ".join(self.problems))


def load_models(settings: Path) -> list[Model | Claude]:
    """Read the [[models]] entries in bugcheck.toml, except those without a key."""
    entries = tomllib.loads(settings.read_text("utf-8")) if settings.exists() else {}
    models: list[Model | Claude] = []
    for entry in entries.get("models", []):
        key = os.environ.get(entry["key_variable"])
        if not key:
            continue
        if entry.get("api") == "anthropic":
            models.append(Claude(entry["name"], key))
        else:
            models.append(Model(entry["name"], entry["base_url"], key))
    return models
