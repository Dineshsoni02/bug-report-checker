from datetime import UTC, datetime

import pytest

from bugcheck import cli, report
from bugcheck.check import Observation, Project
from bugcheck.model import ModelError
from bugcheck.sandbox import SCRIPT_PATH, Run
from bugcheck.write_check import REVIEW

EXAMPLE = "import acme\nacme.get()\n"
CHECK = "import acme\nassert acme.get() == 1\n"
ISSUE = {
    "number": 7,
    "title": "Lookup fails",
    "created_at": "2026-12-10T00:00:00Z",
    "body": f"acme 1.0 raises a KeyError:\n\n```python\n{EXAMPLE}```\n",
}
RELEASES = {
    "1.0": datetime(2026, 12, 1, tzinfo=UTC),
    "1.1": datetime(2026, 12, 20, tzinfo=UTC),
}
PASSED = Run(0, "found\n", "", 1)
KEY_ERROR = Run(1, "", "KeyError: 'id'", 1)
FAILED_CHECK = Run(1, "", f'File "{SCRIPT_PATH}", line 2\nAssertionError: got 0', 1)


@pytest.fixture
def runs(monkeypatch):
    """What each script does on each version, instead of a real sandbox."""
    results: dict[tuple[str, str], Run] = {}

    def observe(sandbox, project, script, versions):
        return [Observation(v, (results[script, v],) * 2) for v, _ in versions]

    monkeypatch.setattr(cli, "observe", observe)
    monkeypatch.setattr(report, "observe", observe)
    monkeypatch.setattr(cli, "stable_releases", lambda package: RELEASES)
    return results


class FakeModel:
    name = "test-model"

    def ask(self, messages, schema, tries):
        if schema is REVIEW:
            return {"explanation": "", "shows_the_bug": True}
        return {
            "result": "script",
            "explanation": "It returns 0 instead of 1.",
            "script": CHECK,
            "packages": [],
        }


class BrokenModel:
    name = "broken-model"

    def ask(self, messages, schema, tries):
        raise ModelError("No answer from broken-model: 429")


def test_confirmed_bug_that_is_already_fixed(runs):
    runs[EXAMPLE, "1.0"], runs[EXAMPLE, "1.1"] = KEY_ERROR, PASSED

    text = cli.check_issue("acme/acme", ISSUE, Project("acme"))

    assert "**Confirmed on 1.0.**" in text
    assert "It no longer fails on 1.1, the latest release." in text
    assert "| 1.0 | `KeyError: 'id'` |" in text
    assert "The example, as written in the report:" in text


def test_check_written_by_the_model(runs):
    runs[EXAMPLE, "1.0"] = PASSED
    runs[CHECK, "1.0"] = runs[CHECK, "1.1"] = FAILED_CHECK

    text = cli.check_issue("acme/acme", ISSUE, Project("acme"), [FakeModel()])

    assert "**Confirmed on 1.0.** It returns 0 instead of 1." in text
    assert "It still fails on 1.1, the latest release." in text
    assert "The check, made with test-model." in text
    assert CHECK in text
    assert "Models that failed" not in text


def test_next_model_takes_over(runs):
    runs[EXAMPLE, "1.0"] = PASSED
    runs[CHECK, "1.0"] = runs[CHECK, "1.1"] = FAILED_CHECK
    models = [BrokenModel(), FakeModel()]

    text = cli.check_issue("acme/acme", ISSUE, Project("acme"), models)

    assert "**Confirmed on 1.0.**" in text
    assert "The check, made with test-model." in text
    assert "so the next one took over:" in text
    assert "- No answer from broken-model: 429" in text


def test_example_is_still_reported_when_every_model_fails(runs):
    runs[EXAMPLE, "1.0"] = runs[EXAMPLE, "1.1"] = PASSED

    text = cli.check_issue("acme/acme", ISSUE, Project("acme"), [BrokenModel()])

    assert "**Needs a check on 1.0.**" in text
    assert "because every model failed:" in text
    assert "- No answer from broken-model: 429" in text


def test_report_without_an_example_or_a_model(runs):
    issue = ISSUE | {"body": "It is broken."}

    text = cli.check_issue("acme/acme", issue, Project("acme"))

    assert "**No example on 1.0.**" in text


@pytest.mark.parametrize(("options", "warned"), [([], True), (["--no-ai"], False)])
def test_missing_key_is_only_mentioned_if_ai_was_wanted(
    runs, monkeypatch, capsys, options, warned
):
    runs[EXAMPLE, "1.0"] = runs[EXAMPLE, "1.1"] = PASSED
    monkeypatch.setattr(cli, "fetch_issue", lambda repository, number: ISSUE)
    monkeypatch.setattr(cli, "load_models", lambda settings: [])
    monkeypatch.setattr("sys.argv", ["bugcheck", "acme/acme", "7", *options])

    assert cli.main() == 0

    printed = capsys.readouterr()
    assert "**Needs a check on 1.0.**" in printed.out
    assert (cli.NO_KEY in printed.err) is warned
