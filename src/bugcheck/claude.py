"""Asks Claude through Anthropic's own library, which is an optional package."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from bugcheck.model import TIME_LIMIT, TRIES, ModelError


@dataclass(frozen=True)
class Claude:
    name: str
    key: str = field(repr=False)

    def ask(self, messages: list[dict], schema: dict, tries: int = TRIES) -> dict:
        """Return the model's answer to a conversation, as JSON of a given shape."""
        try:
            import anthropic
        except ModuleNotFoundError as error:
            raise ModelError(
                f"No answer from {self.name}: it needs the `anthropic` package."
            ) from error

        system, *conversation = messages
        try:
            with anthropic.Anthropic(
                api_key=self.key, max_retries=tries - 1, timeout=TIME_LIMIT
            ) as client:
                answer = client.beta.messages.create(
                    model=self.name,
                    max_tokens=16_000,
                    system=system["content"],
                    messages=conversation,
                    output_config={
                        "effort": "medium",
                        "format": {"type": "json_schema", "schema": schema},
                    },
                    # If a safety filter declines a harmless report by mistake,
                    # Anthropic lets another Claude model answer it.
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
        except anthropic.APIError as error:
            raise ModelError(f"No answer from {self.name}: {error}") from error
        texts = [block.text for block in answer.content if block.type == "text"]
        if answer.stop_reason != "end_turn" or not texts:
            raise ModelError(
                f"No answer from {self.name}: it stopped with `{answer.stop_reason}`."
            )
        return json.loads(texts[-1])
