"""Runs a script on several releases and works out what the result shows."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from bugcheck.sandbox import SCRIPT_PATH, Run, Sandbox

# Each script runs this often, to notice results that change from run to run.
REPEATS = 2

_ERROR = re.compile(
    r"(?:[\w.]+\.)?(\w*(?:[Ee]rror|Exception|Exit|Interrupt|Group))\b.*"
)


@dataclass(frozen=True)
class Project:
    """How to install a project so that its bug reports can run."""

    package: str
    extras: tuple[str, ...] = ()
    also_install: tuple[str, ...] = ()

    def requirements(self, version: str) -> list[str]:
        extras = f"[{','.join(self.extras)}]" if self.extras else ""
        return [f"{self.package}{extras}=={version}", *self.also_install]


def load_project(settings: Path, repository: str) -> Project:
    """Read a repository's entry in bugcheck.toml.

    A repository without an entry is assumed to publish a package of its name.
    """
    projects = tomllib.loads(settings.read_text("utf-8")) if settings.exists() else {}
    entry = projects.get(repository, {})
    return Project(
        package=entry.get("package", repository.split("/")[-1]),
        extras=tuple(entry.get("extras", ())),
        also_install=tuple(entry.get("also_install", ())),
    )


@dataclass(frozen=True)
class Observation:
    """What a script did on one version, over all its runs."""

    version: str
    runs: tuple[Run, ...]

    @property
    def passed(self) -> bool:
        return all(run.exit_code == 0 for run in self.runs)

    @property
    def failed(self) -> bool:
        return all(run.exit_code != 0 for run in self.runs)

    @property
    def timed_out(self) -> bool:
        return any(run.timed_out for run in self.runs)

    @property
    def error(self) -> str | None:
        """The last error in the output, such as `KeyError: 'id'`."""
        for line in reversed(self.runs[0].stderr.splitlines()):
            # Errors inside an exception group are drawn with a border.
            if match := _ERROR.fullmatch(line.strip(" |+-")):
                return match[0]
        return None

    @property
    def check_failed(self) -> bool:
        """Whether an `assert` of the script itself failed, in every run.

        One that fails inside a library doesn't count: the script crashed before
        it could check anything.
        """
        return self.failed and all(_own_assert_failed(run.stderr) for run in self.runs)

    @property
    def stable_output(self) -> list[str]:
        """The printed lines that were the same in every run.

        Leaves out lines with port numbers, times and random IDs, which differ
        between any two runs and say nothing about the bug.
        """
        others = [set(run.stdout.splitlines()) for run in self.runs[1:]]
        return [
            line
            for line in self.runs[0].stdout.splitlines()
            if all(line in other for other in others)
        ]


def _own_assert_failed(stderr: str) -> bool:
    failed, file = False, None
    for line in stderr.splitlines():
        text = line.strip(" |+-")
        if frame := re.match(r'File "([^"]+)", line \d+', text):
            file = frame[1]
        elif re.match(r"AssertionError\b", text):
            failed = file == SCRIPT_PATH
    return failed


def observe(
    sandbox: Sandbox,
    project: Project,
    script: str,
    versions: Iterable[tuple[str, datetime]],
) -> list[Observation]:
    """Run a script on versions, each with the dependencies of a given date."""

    def on_version(version: str, as_of: datetime) -> Observation:
        env_path = sandbox.install(project.requirements(version), as_of)
        with ThreadPoolExecutor(REPEATS) as pool:
            runs = pool.map(lambda _: sandbox.run(env_path, script), range(REPEATS))
            return Observation(version, tuple(runs))

    versions = list(versions)
    with ThreadPoolExecutor(max(len(versions), 1)) as pool:
        return list(pool.map(lambda item: on_version(*item), versions))


def proves_bug(before: Observation, after: Observation) -> bool:
    """Whether a script fails every time before a fix and never after it."""
    return before.failed and not before.timed_out and after.passed


class Verdict(StrEnum):
    CONFIRMED = "Confirmed"
    NEEDS_CHECK = "Needs a check"
    OTHER_ERROR = "Fails, but not as described"
    UNRELIABLE = "Gives different results from run to run"
    TIMED_OUT = "Did not finish"
    CANNOT_RUN = "Can't run as written"
    NO_EXAMPLE = "No example"
    NOT_FOUND = "Not found"
    CANNOT_TEST = "Couldn't be tested"


def judge(seen: Observation, report: str) -> tuple[Verdict, str]:
    """Say what a report's own example shows about the bug, and why."""
    missing = re.match(
        r"ModuleNotFoundError: No module named '([\w.]+)'", seen.error or ""
    )
    if seen.failed and missing:
        return (
            Verdict.CANNOT_RUN,
            f"The example needs `{missing[1]}`, which isn't installed.",
        )
    if seen.timed_out:
        return (
            Verdict.TIMED_OUT,
            f"It was stopped after {seen.runs[0].seconds} seconds.",
        )
    if seen.passed:
        reason = "It runs without an error. Compare what it prints with the report."
        return Verdict.NEEDS_CHECK, reason
    if not seen.failed:
        return Verdict.UNRELIABLE, "It failed in some runs and passed in others."
    name = _ERROR.fullmatch(seen.error)[1] if seen.error else None
    if name == "AssertionError" and re.search(r"^\s*assert\b", report, re.MULTILINE):
        return Verdict.CONFIRMED, "The report's own check fails."
    if name and re.search(rf"\b{name}\b", report):
        return (
            Verdict.CONFIRMED,
            f"It fails with the error in the report: `{seen.error}`",
        )
    return Verdict.OTHER_ERROR, f"It fails with `{seen.error or 'no error message'}`."
