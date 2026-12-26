"""Scores the whole tool, with the model, on reports with a known answer.

Every report is checked on two releases:

- the one before the fix, where the bug is there. A confirmed bug only counts as
  proven if the same script then passes on the release with the fix;
- the one with the fix, where it isn't. A confirmed bug is a false alarm.

The model never sees the fix, or what its script does on the other release.

    python eval/run_ai.py dev_cases.json      # for tuning the prompt
    python eval/run_ai.py cases.json          # for the final score
"""

import hashlib
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from bugcheck.check import Verdict, load_project, observe, proves_bug
from bugcheck.model import Model, ModelError, load_model
from bugcheck.report import check_report
from bugcheck.sandbox import Sandbox, SandboxError

HERE = Path(__file__).parent
SETTINGS = HERE.parent / "bugcheck.toml"
PROJECT = load_project(SETTINGS, "PrefectHQ/fastmcp")
SANDBOX = Sandbox()
ANSWERS = HERE / ".answers"

# The free tier allows 15 requests a minute.
SECONDS_APART = 60 / 14
_turn = threading.Lock()
_next_request = 0.0


def wait_for_turn() -> None:
    global _next_request
    with _turn:
        now = time.monotonic()
        start = max(now, _next_request)
        _next_request = start + SECONDS_APART
    time.sleep(start - now)


@dataclass(frozen=True)
class SavedAnswers:
    """A model whose answers are kept on disk, so a repeated run asks nothing twice."""

    model: Model
    sample: int

    @property
    def name(self) -> str:
        return self.model.name

    def ask(self, messages: list[dict], schema: dict) -> dict:
        request = json.dumps([self.name, self.sample, messages, schema])
        saved = ANSWERS / f"{hashlib.sha256(request.encode()).hexdigest()[:24]}.json"
        if saved.exists():
            return json.loads(saved.read_text("utf-8"))["answer"]
        wait_for_turn()
        started = time.monotonic()
        answer = self.model.ask(messages, schema)
        print(f"{time.monotonic() - started:4.0f}s", file=sys.stderr, flush=True)
        ANSWERS.mkdir(exist_ok=True)
        text = json.dumps({"messages": messages, "answer": answer}, ensure_ascii=False)
        saved.write_text(text, "utf-8")
        return answer


def check(case: dict, on: str, model: SavedAnswers) -> dict:
    releases = {
        "before": (case["before"], datetime.fromisoformat(case["created"])),
        "after": (
            case["after"],
            datetime.fromisoformat(case["after_released"]) + timedelta(days=1),
        ),
    }
    outcome = {"number": case["number"], "title": case["title"], "on": on}
    try:
        result = check_report(
            case["title"], case["body"], PROJECT, releases[on], SANDBOX, model
        )
        outcome |= {
            "verdict": result.verdict,
            "reason": result.reason,
            "error": result.seen.error if result.seen else None,
            "written_by": result.written_by,
            "attempts": result.attempts,
        }
        if on == "before" and result.verdict is Verdict.CONFIRMED:
            fixed = observe(
                SANDBOX, result.project, result.script, [releases["after"]]
            )[0]
            outcome["proves_bug"] = proves_bug(result.seen, fixed)
            outcome["error_after_fix"] = fixed.error
        if result.written_by:
            outcome["packages"] = result.project.also_install
            outcome["script"] = result.script
    except (ModelError, SandboxError) as error:
        outcome["stopped_by"] = f"{type(error).__name__}: {error}"
    return outcome


def main(
    cases_file: str,
    sample: str = "1",
    only: str = "before,after",
    other_model: str | None = None,
    numbers: str = "",
) -> None:
    cases = json.loads((HERE / cases_file).read_text("utf-8"))
    if numbers:
        cases = [case for case in cases if str(case["number"]) in numbers.split(",")]
    model = load_model(SETTINGS)
    if model is None:
        sys.exit("Set the variable named in bugcheck.toml to an API key.")
    if other_model and other_model != "-":
        model = replace(model, name=other_model)
    model = SavedAnswers(model, int(sample))
    started = time.monotonic()
    jobs = [(case, on) for on in only.split(",") for case in cases]
    with ThreadPoolExecutor(12) as pool:
        outcomes = list(pool.map(lambda job: check(*job, model), jobs))

    if not numbers:
        out = HERE / "results" / f"{Path(cases_file).stem}.{model.name}.{sample}.json"
        out.parent.mkdir(exist_ok=True)
        text = json.dumps(outcomes, indent=1, ensure_ascii=False)
        out.write_text(f"{text}\n", "utf-8")
    for outcome in outcomes:
        print(summary(outcome))
    print(score(outcomes), f"({time.monotonic() - started:.0f}s)")


def summary(outcome: dict) -> str:
    if "stopped_by" in outcome:
        note = outcome["stopped_by"][:150]
    elif outcome["on"] == "after":
        note = "FALSE ALARM" if outcome["verdict"] == Verdict.CONFIRMED else ""
    elif outcome["verdict"] == Verdict.CONFIRMED:
        note = "proven" if outcome["proves_bug"] else "WRONG CHECK, fails after the fix"
    else:
        note = "missed"
    who = f"AI, try {outcome['attempts']}" if outcome.get("written_by") else "example"
    verdict = outcome.get("verdict", "-")
    return f"#{outcome['number']} {outcome['on']:<6} {verdict:<20} {who:<10} {note}"


def score(outcomes: list[dict]) -> str:
    """Count the finished checks only. One that was stopped shows nothing."""
    finished = [outcome for outcome in outcomes if "stopped_by" not in outcome]
    before = [outcome for outcome in finished if outcome["on"] == "before"]
    after = [outcome for outcome in finished if outcome["on"] == "after"]
    confirmed = [o for o in before if o["verdict"] == Verdict.CONFIRMED]
    proven = sum(outcome["proves_bug"] for outcome in confirmed)
    alarms = sum(outcome["verdict"] == Verdict.CONFIRMED for outcome in after)
    return (
        f"\nWith the bug: {proven} of {len(before)} proven, "
        f"{len(confirmed) - proven} confirmed by a wrong check\n"
        f"Without the bug: {alarms} of {len(after)} confirmed (false alarms)\n"
        f"Not finished: {len(outcomes) - len(finished)} of {len(outcomes)}"
    )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(*sys.argv[1:])
