from datetime import UTC, datetime

from bugcheck import cli
from bugcheck.check import Observation, Project
from bugcheck.sandbox import Run

ISSUE = {
    "number": 7,
    "title": "Lookup fails",
    "created_at": "2026-12-10T00:00:00Z",
    "body": "acme 1.0 raises a KeyError:\n\n```python\nimport acme\nacme.get()\n```\n",
}
RELEASES = {
    "1.0": datetime(2026, 12, 1, tzinfo=UTC),
    "1.1": datetime(2026, 12, 20, tzinfo=UTC),
}


def test_confirmed_bug_that_is_already_fixed(monkeypatch):
    def observe(sandbox, project, script, versions):
        assert script == "import acme\nacme.get()\n"
        runs = {
            "1.0": (Run(1, "", "KeyError: 'id'", 1),) * 2,
            "1.1": (Run(0, "found\n", "", 1),) * 2,
        }
        return [Observation(version, runs[version]) for version, _ in versions]

    monkeypatch.setattr(cli, "observe", observe)
    monkeypatch.setattr(cli, "stable_releases", lambda package: RELEASES)

    report = cli.check_issue("acme/acme", ISSUE, Project("acme"))

    assert "**Confirmed on 1.0.**" in report
    assert "It no longer fails on 1.1, the latest release." in report
    assert "| 1.0 | `KeyError: 'id'` |" in report


def test_report_without_an_example():
    issue = ISSUE | {"body": "It is broken."}

    assert "**No example.**" in cli.check_issue("acme/acme", issue, Project("acme"))
