"""Picks the evaluation cases by rule, so that none are chosen by hand.

Takes the newest closed bug reports of FastMCP that meet all of these:

- it is about the Python library and was closed as fixed;
- the fix is a merged pull request to `main` that changed library code;
- the report includes a Python example that imports FastMCP;
- one stable release came out before the report, and a later one has the fix.

Needs the GitHub CLI and a clone of FastMCP:

    python eval/select_cases.py path/to/fastmcp eval/cases.json
    python eval/select_cases.py path/to/fastmcp eval/dev_cases.json 2026-12-06

The second set is older than the first. Prompts are tuned on it, so that the
first set stays unseen until the final score.
"""

import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from bugcheck.issue import example_script, reported_version
from bugcheck.releases import stable_releases, version_key, version_to_test

CASES = 20
LIBRARY = re.compile(r"(fastmcp_\w+|src)/.*\.py$")
QUERY = """
query($after: String) { repository(owner: "PrefectHQ", name: "fastmcp") {
  issues(states: CLOSED, labels: ["bug"], first: 50, after: $after,
         orderBy: {field: CREATED_AT, direction: DESC}) {
    pageInfo { endCursor }
    nodes { number title createdAt stateReason lastEditedAt body
      labels(first: 15) { nodes { name } }
      closedByPullRequestsReferences(first: 5) { nodes {
        number merged mergedAt baseRefName mergeCommit { oid }
        files(first: 50) { nodes { path } } } } } } } }
"""


def run(*command: str) -> str:
    return subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def closed_bugs():
    after = None
    while True:
        cursor = ["-F", f"after={after}"] if after else []
        reply = json.loads(run("gh", "api", "graphql", "-f", f"query={QUERY}", *cursor))
        issues = reply["data"]["repository"]["issues"]
        yield from issues["nodes"]
        after = issues["pageInfo"]["endCursor"]
        if not after:
            return


def library_fix(issue: dict) -> dict | None:
    fixes = [
        pull
        for pull in issue["closedByPullRequestsReferences"]["nodes"]
        if pull["merged"]
        and pull["baseRefName"] == "main"
        and any(LIBRARY.match(file["path"]) for file in pull["files"]["nodes"])
    ]
    return max(fixes, key=lambda pull: pull["mergedAt"], default=None)


def main(clone: str, out: str, created_before: str = "9999") -> None:
    releases = stable_releases("fastmcp")
    skipped: Counter[str] = Counter()
    cases = []
    for issue in closed_bugs():
        if issue["createdAt"] >= created_before:
            continue
        body = issue["body"].replace("\r\n", "\n")
        labels = {label["name"] for label in issue["labels"]["nodes"]}
        if "lang:ts" in labels:
            skipped["TypeScript library"] += 1
            continue
        if issue["stateReason"] != "COMPLETED":
            skipped["not closed as fixed"] += 1
            continue
        fix = library_fix(issue)
        if fix is None:
            skipped["no merged fix to library code"] += 1
            continue
        if example_script(body, "fastmcp") is None:
            skipped["no Python example"] += 1
            continue
        created = datetime.fromisoformat(issue["createdAt"])
        before = version_to_test(releases, reported_version(body, "fastmcp"), created)
        commit = fix["mergeCommit"]["oid"]
        tags = run("git", "-C", clone, "tag", "--contains", commit).split()
        fixed = [tag[1:] for tag in tags if tag[1:] in releases]
        if before is None or not fixed:
            skipped["fix not in a stable release yet"] += 1
            continue
        after = min(fixed, key=version_key)
        cases.append(
            {
                "number": issue["number"],
                "title": issue["title"],
                "created": issue["createdAt"],
                "edited_later": issue["lastEditedAt"] is not None,
                "before": before,
                "after": after,
                "after_released": releases[after].isoformat(),
                "fix": fix["number"],
                "body": body,
            }
        )
        if len(cases) == CASES:
            break
    text = json.dumps(cases, indent=1, ensure_ascii=False)
    Path(out).write_text(f"{text}\n", "utf-8")
    print(
        f"{len(cases)} cases, {cases[-1]['created'][:10]} to {cases[0]['created'][:10]}"
    )
    print("skipped:", dict(skipped))
    for case in cases:
        print(
            f"#{case['number']} {case['before']} -> {case['after']}  {case['title'][:90]}"
        )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(*sys.argv[1:])
