"""Reads what a bug report says: its example code and the version it names."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

_FENCE = re.compile(r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>[\w+-]*)")


@dataclass(frozen=True)
class CodeBlock:
    language: str
    text: str


def code_blocks(markdown: str) -> list[CodeBlock]:
    """Return the fenced code blocks of a Markdown text, in order."""
    blocks = []
    lines = iter(markdown.splitlines())
    for line in lines:
        opening = _FENCE.match(line)
        if not opening:
            continue
        body = []
        for inner in lines:
            text = inner.strip()
            if len(text) >= len(opening["fence"]) and set(text) == {
                opening["fence"][0]
            }:
                break
            body.append(inner.removeprefix(opening["indent"]))
        blocks.append(CodeBlock(opening["lang"].lower(), "\n".join(body) + "\n"))
    return blocks


def example_script(markdown: str, package: str) -> str | None:
    """Return the report's own runnable example, or None if there isn't one.

    An example counts as runnable if it is valid Python that imports the
    package. If several do, the longest is taken as the most complete.
    """
    module = package.replace("-", "_").lower()
    examples = [
        block.text
        for block in code_blocks(markdown)
        if block.language in {"", "python", "python3", "py"}
        and _imports(block.text, module)
    ]
    return max(examples, key=len, default=None)


def reported_version(markdown: str, package: str) -> str | None:
    """Return the version the report names, as in `FastMCP version: 4.2.10`."""
    name = re.escape(package)
    found = re.search(
        rf"\b{name}\b[^\n\d]{{0,25}}(\d+(?:\.\d+)+)", markdown, re.IGNORECASE
    )
    return found[1] if found else None


def _imports(code: str, module: str) -> bool:
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return False
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    # Sibling packages count too: `fastmcp_tasks` belongs to `fastmcp`.
    return any(re.match(rf"{re.escape(module)}(\.|_|$)", name) for name in names)
