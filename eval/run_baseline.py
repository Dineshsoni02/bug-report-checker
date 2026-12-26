"""Runs every case's own example, exactly as filed, before and after the fix.

No AI is involved. This is the score that an AI-written script has to beat.
A script proves a bug if it fails on the release before the fix and passes on
the release with it. If the example counts as confirmed on the release with the
fix, that is a false alarm.

    python eval/run_baseline.py cases.json
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from bugcheck.check import (
    Observation,
    Verdict,
    judge,
    load_project,
    observe,
    proves_bug,
)
from bugcheck.issue import example_script
from bugcheck.sandbox import Sandbox, SandboxError

HERE = Path(__file__).parent
PROJECT = load_project(HERE.parent / "bugcheck.toml", "PrefectHQ/fastmcp")
SANDBOX = Sandbox()


def evaluate(case: dict) -> dict:
    script = example_script(case["body"], PROJECT.package)
    versions = [
        # Dependencies are the ones that were available at the time.
        (case["before"], datetime.fromisoformat(case["created"])),
        (
            case["after"],
            datetime.fromisoformat(case["after_released"]) + timedelta(days=1),
        ),
    ]
    result = {key: case[key] for key in ("number", "title", "before", "after")}
    try:
        before, after = observe(SANDBOX, PROJECT, script, versions)
    except SandboxError as error:
        return result | {"sandbox_error": str(error)}
    return result | {
        "verdict": judge(before, case["body"])[0],
        "verdict_after_fix": judge(after, case["body"])[0],
        "proves_bug": proves_bug(before, after),
        "output_changes": before.stable_output != after.stable_output,
        "on_before": outcome(before),
        "on_after": outcome(after),
    }


def outcome(seen: Observation) -> dict:
    return {
        "exit_codes": [run.exit_code for run in seen.runs],
        "error": seen.error,
        "output": seen.stable_output[-40:],
    }


def main(cases_file: str) -> None:
    cases = json.loads((HERE / cases_file).read_text("utf-8"))
    started = time.monotonic()
    with ThreadPoolExecutor(len(cases)) as pool:
        results = list(pool.map(evaluate, cases))
    text = json.dumps(results, indent=1, ensure_ascii=False)
    out = HERE / "results" / f"{Path(cases_file).stem}.no-ai.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(f"{text}\n", "utf-8")

    for result in results:
        if "sandbox_error" in result:
            print(f"#{result['number']} SANDBOX ERROR {result['sandbox_error']}")
            continue
        note = "proves the bug" if result["proves_bug"] else ""
        if not note and result["output_changes"]:
            note = "shows a difference, but checks nothing"
        print(f"#{result['number']}  {result['verdict']:<28} {note}")
    proven = sum(r.get("proves_bug", False) for r in results)
    alarms = sum(r.get("verdict_after_fix") == Verdict.CONFIRMED for r in results)
    print(f"\nWith the bug: {proven} of {len(results)} proven")
    print(f"Without the bug: {alarms} of {len(results)} confirmed (false alarms)")
    print(f"({time.monotonic() - started:.0f}s)")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(*sys.argv[1:])
