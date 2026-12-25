import pytest

from bugcheck.issue import code_blocks, example_script, reported_version

REPORT = """\
### What happened?

The tool returns nothing.

```python
from fastmcp import FastMCP
print(FastMCP("demo"))
```

Output:

```
FastMCP('demo')
```
"""


def test_code_blocks_keep_language_and_order():
    blocks = code_blocks(REPORT)

    assert [block.language for block in blocks] == ["python", ""]
    assert blocks[1].text == "FastMCP('demo')\n"


def test_indented_block_in_a_list_loses_the_list_indent():
    (block,) = code_blocks(
        "1. Run this:\n\n   ```py\n   if True:\n       x = 1\n   ```\n"
    )

    assert block.text == "if True:\n    x = 1\n"


def test_longer_fence_can_contain_a_shorter_one():
    (block,) = code_blocks("````markdown\n```python\nx = 1\n```\n````\n")

    assert block.text == "```python\nx = 1\n```\n"


def test_unclosed_block_runs_to_the_end():
    (block,) = code_blocks("```python\nx = 1\n")

    assert block.text == "x = 1\n"


def test_example_is_the_block_that_imports_the_package():
    assert example_script(REPORT, "fastmcp").startswith("from fastmcp import FastMCP")


@pytest.mark.parametrize(
    "code",
    [
        "import json\nprint(json.dumps(1))",  # doesn't use the package
        "from fastmcp import FastMCP\nmcp = FastMCP(",  # incomplete
        "from fastmcpx import FastMCP",  # another package
    ],
)
def test_unusable_code_is_not_an_example(code: str):
    assert example_script(f"```python\n{code}\n```", "fastmcp") is None


@pytest.mark.parametrize(
    "line", ["import fastmcp", "from fastmcp.tools import Tool", "import fastmcp_tasks"]
)
def test_submodules_and_sibling_packages_count(line: str):
    assert example_script(f"```python\n{line}\n```", "fastmcp") == f"{line}\n"


@pytest.mark.parametrize(
    ("text", "version"),
    [
        ("FastMCP version: 4.2.9 (main @ dbb5f4cfc)\nMCP version: 2.3.0", "4.2.9"),
        ("FastMCP 4.2.7, MCP 2.3.0, Python 3.12.6", "4.2.7"),
        ("pip install fastmcp==4.2.10", "4.2.10"),
        ("Python 3.12.6 on Windows 11", None),
    ],
)
def test_reported_version(text: str, version: str | None):
    assert reported_version(text, "fastmcp") == version
