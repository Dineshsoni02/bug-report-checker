import pytest

from bugcheck.check import (
    Observation,
    Project,
    Verdict,
    judge,
    load_project,
    proves_bug,
)
from bugcheck.sandbox import Run

KEY_ERROR = """\
Traceback (most recent call last):
  File "/tmp/script.py", line 3, in <module>
KeyError: 'id'
"""
GROUPED_ERROR = """\
  + Exception Group Traceback (most recent call last):
  | ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)
  +-+---------------- 1 ----------------
    | Traceback (most recent call last):
    | mcp.shared.exceptions.MCPError: Connection closed
    +------------------------------------
"""


def seen(*exit_codes: int, stderr: str = "", timed_out: bool = False) -> Observation:
    runs = tuple(Run(code, "", stderr, 1, timed_out) for code in exit_codes)
    return Observation("1.0", runs)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (seen(1, 1), seen(0, 0), True),
        (
            seen(1, 1),
            seen(1, 1),
            False,
        ),  # the fix doesn't help, so it's another problem
        (seen(0, 0), seen(0, 0), False),  # never notices the bug
        (seen(1, 0), seen(0, 0), False),  # only sometimes
        (seen(1, 1), seen(0, 1), False),
        (seen(124, 124, timed_out=True), seen(0, 0), False),  # slow isn't proof
    ],
)
def test_proof_fails_before_the_fix_and_passes_after(before, after, expected):
    assert proves_bug(before, after) is expected


@pytest.mark.parametrize(
    ("stderr", "error"),
    [
        (KEY_ERROR, "KeyError: 'id'"),
        (GROUPED_ERROR, "mcp.shared.exceptions.MCPError: Connection closed"),
        (
            "socket.gaierror: [Errno -3] No such host",
            "socket.gaierror: [Errno -3] No such host",
        ),
        ("WARNING: something else", None),
        ("", None),
    ],
)
def test_error_is_the_last_one_raised(stderr: str, error: str | None):
    assert seen(1, stderr=stderr).error == error


def test_output_that_changes_between_runs_is_ignored():
    first = Run(0, "port 4001\nconnected = True\n", "", 1)
    second = Run(0, "port 4002\nconnected = True\n", "", 1)

    assert Observation("1.0", (first, second)).stable_output == ["connected = True"]


@pytest.mark.parametrize(
    ("observation", "report", "verdict"),
    [
        (seen(1, 1, stderr=KEY_ERROR), "It raises a KeyError.", Verdict.CONFIRMED),
        (seen(1, 1, stderr=KEY_ERROR), "It is slow.", Verdict.OTHER_ERROR),
        (
            seen(1, 1, stderr="AssertionError"),
            "```python\nassert add(1, 1) == 2\n```",
            Verdict.CONFIRMED,
        ),
        (
            seen(1, 1, stderr="ModuleNotFoundError: No module named 'fastapi'"),
            "It raises a ModuleNotFoundError.",
            Verdict.CANNOT_RUN,
        ),
        (seen(0, 0), "It prints the wrong total.", Verdict.NEEDS_CHECK),
        (seen(1, 0, stderr=KEY_ERROR), "It raises a KeyError.", Verdict.UNRELIABLE),
        (seen(124, 124, timed_out=True), "It hangs.", Verdict.TIMED_OUT),
    ],
)
def test_verdict(observation: Observation, report: str, verdict: Verdict):
    assert judge(observation, report)[0] is verdict


def test_project_settings(tmp_path):
    settings = tmp_path / "bugcheck.toml"
    settings.write_text(
        '["acme/tools"]\npackage = "acme"\nextras = ["cli"]\nalso_install = ["rich"]\n'
    )

    project = load_project(settings, "acme/tools")
    assert project.requirements("1.2") == ["acme[cli]==1.2", "rich"]


def test_project_without_settings_uses_the_repository_name(tmp_path):
    assert load_project(tmp_path / "none.toml", "acme/tools") == Project("tools")
