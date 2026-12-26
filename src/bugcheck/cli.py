"""Checks one GitHub issue and prints a report. Never writes to GitHub."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from bugcheck.check import Observation, Project, load_project, observe
from bugcheck.issue import reported_version
from bugcheck.model import ModelError
from bugcheck.pool import Pool, load_models
from bugcheck.releases import stable_releases, version_key, version_to_test
from bugcheck.report import Result, check_report
from bugcheck.sandbox import Sandbox, SandboxError

NO_KEY = (
    "No key for a model was found, so this only runs the report's own example. "
    "bugcheck.toml names the variables that can hold one."
)


def fetch_issue(repository: str, number: int) -> dict:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/issues/{number}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "bugcheck"},
    )
    if token := os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def check_issue(
    repository: str, issue: dict, project: Project, models: Sequence = ()
) -> str:
    """Check a report on the release it is about and on the latest one."""
    body = (issue["body"] or "").replace("\r\n", "\n")
    heading = f"# {repository}#{issue['number']}: {issue['title']}\n"
    created = datetime.fromisoformat(issue["created_at"])
    releases = stable_releases(project.package)
    version = version_to_test(
        releases, reported_version(body, project.package), created
    )
    if version is None:
        return f"{heading}\n**No release.** Nothing was published before this report.\n"

    sandbox, pool = Sandbox(), Pool(models)
    report = (issue["title"], body, project, (version, created), sandbox)
    failed = "Models that failed, so the next one took over:"
    try:
        result = check_report(*report, pool if models else None)
    except ModelError:
        result = check_report(*report)
        failed = "No check was written, because every model failed:"
    seen = [result.seen] if result.seen else []
    latest = max(releases, key=version_key)
    if result.script and latest != version:
        release = (latest, datetime.now(UTC))
        seen += observe(sandbox, result.project, result.script, [release])
    lines = [heading, describe(result, version, seen)]
    if pool.problems:
        lines += [failed, "", *(f"- {problem}" for problem in pool.problems), ""]
    return "\n".join(lines)


def describe(result: Result, version: str, seen: list[Observation]) -> str:
    lines = [f"**{result.verdict} on {version}.** {result.reason}"]
    if len(seen) > 1 and seen[0].failed:
        now = "no longer fails" if seen[1].passed else "still fails"
        lines += ["", f"It {now} on {seen[1].version}, the latest release."]
    if seen:
        lines += ["", "| Version | Result |", "|---|---|"]
    for item in seen:
        outcome = "no error" if item.passed else f"`{item.error or 'stopped'}`"
        lines.append(f"| {item.version} | {outcome} |")
    for item in seen:
        if item.stable_output:
            printed = "\n".join(item.stable_output[-15:])
            lines += ["", f"Printed on {item.version}:", "", "```text", printed, "```"]
    if result.script:
        source = "The example, as written in the report:"
        if result.written_by:
            source = f"The check, made with {result.written_by}. Read it before you "
            source += "rely on it:"
        lines += ["", source, "", "```python", result.script.rstrip(), "```"]
    return "\n".join([*lines, ""])


def main() -> int:
    parser = argparse.ArgumentParser(prog="bugcheck", description=__doc__)
    parser.add_argument("repository", help="for example PrefectHQ/fastmcp")
    parser.add_argument("issue", type=int, help="the issue number")
    parser.add_argument("--settings", type=Path, default=Path("bugcheck.toml"))
    parser.add_argument(
        "--no-ai",
        action="store_true",
        help="only run the report's own example, and send nothing to a model",
    )
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        issue = fetch_issue(options.repository, options.issue)
        project = load_project(options.settings, options.repository)
        models = [] if options.no_ai else load_models(options.settings)
        if not models and not options.no_ai:
            print(NO_KEY, file=sys.stderr)
        print(check_issue(options.repository, issue, project, models))
    except (SandboxError, urllib.error.URLError) as error:
        print(f"bugcheck could not check this issue: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
