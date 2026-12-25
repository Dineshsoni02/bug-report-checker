"""Checks one GitHub issue and prints a report. Never writes to GitHub."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from bugcheck.check import Observation, Project, judge, load_project, observe
from bugcheck.issue import example_script, reported_version
from bugcheck.releases import stable_releases, version_key, version_to_test
from bugcheck.sandbox import Sandbox, SandboxError


def fetch_issue(repository: str, number: int) -> dict:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/issues/{number}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "bugcheck"},
    )
    if token := os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def check_issue(repository: str, issue: dict, project: Project) -> str:
    """Test a report's example on the reported and the latest release."""
    body = (issue["body"] or "").replace("\r\n", "\n")
    title = f"# {repository}#{issue['number']}: {issue['title']}\n"
    script = example_script(body, project.package)
    if script is None:
        return f"{title}\n**No example.** The report has no complete Python example.\n"

    created = datetime.fromisoformat(issue["created_at"])
    releases = stable_releases(project.package)
    version = version_to_test(
        releases, reported_version(body, project.package), created
    )
    if version is None:
        return f"{title}\n**No release.** Nothing was published before this report.\n"
    versions = [(version, created)]
    latest = max(releases, key=version_key)
    if latest != version:
        versions.append((latest, datetime.now(UTC)))
    seen = observe(Sandbox(), project, script, versions)
    return title + describe(body, script, seen)


def describe(body: str, script: str, seen: list[Observation]) -> str:
    verdict, reason = judge(seen[0], body)
    lines = ["", f"**{verdict} on {seen[0].version}.** {reason}"]
    if seen[0].failed and len(seen) > 1:
        now = "no longer fails" if seen[1].passed else "still fails"
        lines += ["", f"It {now} on {seen[1].version}, the latest release."]
    lines += ["", "| Version | Result |", "|---|---|"]
    for item in seen:
        result = "no error" if item.passed else f"`{item.error or 'stopped'}`"
        lines.append(f"| {item.version} | {result} |")
    for item in seen:
        if item.stable_output:
            printed = "\n".join(item.stable_output[-15:])
            lines += ["", f"Printed on {item.version}:", "", "```text", printed, "```"]
    lines += ["", "The example, as written in the report:", "", "```python"]
    return "\n".join([*lines, script.rstrip(), "```", ""])


def main() -> int:
    parser = argparse.ArgumentParser(prog="bugcheck", description=__doc__)
    parser.add_argument("repository", help="for example PrefectHQ/fastmcp")
    parser.add_argument("issue", type=int, help="the issue number")
    parser.add_argument("--settings", type=Path, default=Path("bugcheck.toml"))
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        issue = fetch_issue(options.repository, options.issue)
        project = load_project(options.settings, options.repository)
        print(check_issue(options.repository, issue, project))
    except (SandboxError, urllib.error.URLError) as error:
        print(f"bugcheck could not check this issue: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
