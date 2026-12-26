"""Decides whether the bug in a report is in one release."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from bugcheck.check import Observation, Project, Verdict, judge, observe
from bugcheck.issue import example_script
from bugcheck.model import Model
from bugcheck.sandbox import Sandbox
from bugcheck.write_check import instructions, question, write_check


@dataclass(frozen=True)
class Result:
    """The verdict, and what it takes to run the deciding script again."""

    verdict: Verdict
    reason: str
    project: Project
    script: str | None = None
    seen: Observation | None = None
    written_by: str | None = None
    attempts: int = 0


def check_report(
    title: str,
    body: str,
    project: Project,
    release: tuple[str, datetime],
    sandbox: Sandbox,
    model: Model | None = None,
) -> Result:
    """Run the report's own example, and a check that the model writes from it.

    Without a model, or if it can't write a check, the example alone decides.
    """

    def with_packages(packages: tuple[str, ...]) -> Project:
        return replace(project, also_install=(*project.also_install, *packages))

    def run(script: str, packages: tuple[str, ...] = ()) -> Observation:
        return observe(sandbox, with_packages(packages), script, [release])[0]

    script = example_script(body, project.package)
    example = run(script) if script else None
    problem = ""
    if model:
        version = release[0]
        requirements = project.requirements(version)
        check = write_check(
            model.ask,
            run,
            instructions(requirements, project.package, sandbox.time_limit),
            question(title, body, version, example),
        )
        if check.script:
            return Result(
                check.verdict,
                check.explanation,
                with_packages(check.packages),
                check.script,
                check.seen,
                written_by=model.name,
                attempts=check.attempts,
            )
        problem = f" No check could be written: {check.explanation}"
    if example is None:
        reason = f"The report has no complete Python example.{problem}"
        return Result(Verdict.NO_EXAMPLE, reason, project)
    verdict, reason = judge(example, body)
    return Result(verdict, reason + problem, project, script, example)
