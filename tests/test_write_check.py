import pytest

from bugcheck.check import Observation, Verdict
from bugcheck.sandbox import SCRIPT_PATH, Run, SandboxError
from bugcheck.write_check import ATTEMPTS, REVIEW, write_check

FAILED_CHECK = f"""\
Traceback (most recent call last):
  File "{SCRIPT_PATH}", line 9, in <module>
    assert items == [1, 2], f"expected [1, 2], got {{items}}"
AssertionError: expected [1, 2], got []
"""
CRASH = f"""\
Traceback (most recent call last):
  File "{SCRIPT_PATH}", line 3, in <module>
    client.call()
TypeError: call() missing 1 required positional argument: 'name'
"""

# An error inside a task group is drawn with a border.
FAILED_IN_TASK_GROUP = f"""\
  + Exception Group Traceback (most recent call last):
  |   File "/data/envs/a/lib/anyio/_core.py", line 7, in __aexit__
  | ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)
  +-+---------------- 1 ----------------
    |   File "{SCRIPT_PATH}", line 9, in main
    | AssertionError: expected 2
    +------------------------------------
"""


def seen(exit_code: int, stderr: str = "", stdout: str = "") -> Observation:
    return Observation("1.0", (Run(exit_code, stdout, stderr, 1),) * 2)


def answer(result: str = "script", script: str = "", **more) -> dict:
    return {
        "result": result,
        "explanation": "Why.",
        "script": script,
        "packages": [],
    } | more


class Conversation:
    """Plays the model with prepared answers, and the sandbox with prepared results.

    `objections` are the reviews of failed checks. None means that the reviewer
    agrees that the failure shows the bug.
    """

    def __init__(
        self,
        answers: list[dict],
        results: dict[str, Observation | Exception],
        objections: tuple[str | None, ...] = (None,),
    ):
        self.answers = iter(answers)
        self.objections = iter(objections)
        self.results = results
        self.ran = []
        self.told = []
        self.choices = []
        self.reviewed = []

    def ask(self, messages: list[dict], schema: dict) -> dict:
        if schema is REVIEW:
            self.reviewed.append(messages)
            objection = next(self.objections)
            return {"explanation": objection or "", "shows_the_bug": objection is None}
        self.choices.append(schema["properties"]["result"]["enum"])
        self.told.append(messages[-1]["content"])
        return next(self.answers)

    def run(self, script: str, packages: tuple[str, ...]) -> Observation:
        self.ran.append((script, packages))
        result = self.results[script]
        if isinstance(result, Exception):
            raise result
        return result

    def check(self):
        return write_check(self.ask, self.run, "instructions", "question")


def test_failing_check_confirms_the_bug():
    talk = Conversation([answer(script="good")], {"good": seen(1, FAILED_CHECK)})

    check = talk.check()

    assert (check.verdict, check.script, check.attempts) == (
        Verdict.CONFIRMED,
        "good",
        1,
    )


def test_model_sees_a_crash_and_corrects_the_script():
    talk = Conversation(
        [answer(script="broken"), answer(script="good")],
        {"broken": seen(1, CRASH), "good": seen(1, FAILED_CHECK)},
    )

    check = talk.check()

    assert (check.verdict, check.script, check.attempts) == (
        Verdict.CONFIRMED,
        "good",
        2,
    )
    assert "TypeError: call() missing 1 required" in talk.told[1]


def test_reviewer_can_reject_a_check_that_fails_for_another_reason():
    talk = Conversation(
        [answer(script="bad setup"), answer(script="good")],
        {"bad setup": seen(1, FAILED_CHECK), "good": seen(1, FAILED_CHECK)},
        objections=("The server was not ready.", None),
    )

    check = talk.check()

    assert (check.verdict, check.script) == (Verdict.CONFIRMED, "good")
    assert "The server was not ready." in talk.told[1]
    assert len(talk.reviewed) == 2
    # The reviewer judges the script and its result, not the writer's story.
    review = talk.reviewed[0]
    assert [message["role"] for message in review] == ["system", "user"]
    assert "bad setup" in review[1]["content"]
    assert "Why." not in review[1]["content"]


def test_nothing_is_confirmed_if_the_reviewer_rejects_every_check():
    talk = Conversation(
        [answer(script="same")] * ATTEMPTS,
        {"same": seen(1, FAILED_CHECK)},
        objections=("Not the bug.",) * ATTEMPTS,
    )

    assert talk.check().verdict is Verdict.CANNOT_TEST


def test_bug_that_is_not_there():
    talk = Conversation(
        [answer(script="fine"), answer("bug_not_there")],
        {"fine": seen(0, stdout="items = [1, 2]\n")},
    )

    check = talk.check()

    assert (check.verdict, check.script) == (Verdict.NOT_FOUND, "fine")
    assert "items = [1, 2]" in talk.told[1]


def test_a_script_is_the_only_possible_answer_until_one_has_run():
    talk = Conversation(
        [answer(script="broken"), answer("cannot_test")], {"broken": seen(1, CRASH)}
    )

    check = talk.check()

    assert talk.choices == [["script"], ["script", "bug_not_there", "cannot_test"]]
    assert (check.verdict, check.explanation) == (Verdict.CANNOT_TEST, "Why.")


def test_bug_is_not_dismissed_while_the_script_is_broken():
    talk = Conversation(
        [answer(script="broken"), answer("bug_not_there"), answer(script="good")],
        {"broken": seen(1, CRASH), "good": seen(1, FAILED_CHECK)},
    )

    assert talk.check().verdict is Verdict.CONFIRMED


def test_packages_are_installed_and_a_failed_install_is_reported():
    talk = Conversation(
        [
            answer(script="needs", packages=["no-such-package"]),
            answer(script="good", packages=["google-genai"]),
        ],
        {
            "needs": SandboxError("Could not install no-such-package"),
            "good": seen(1, FAILED_CHECK),
        },
    )

    check = talk.check()

    assert talk.ran == [("needs", ("no-such-package",)), ("good", ("google-genai",))]
    assert "Could not install no-such-package" in talk.told[1]
    assert (check.verdict, check.packages) == (Verdict.CONFIRMED, ("google-genai",))


@pytest.mark.parametrize(
    ("result", "verdict"),
    [
        (seen(1, CRASH), Verdict.CANNOT_TEST),
        (seen(0), Verdict.NOT_FOUND),
    ],
)
def test_stops_after_a_few_attempts(result: Observation, verdict: Verdict):
    talk = Conversation([answer(script="same")] * ATTEMPTS, {"same": result})

    check = talk.check()

    assert (check.verdict, check.attempts) == (verdict, ATTEMPTS)


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        (FAILED_CHECK, True),
        (CRASH, False),
        # The library's own assert: the script used it wrongly.
        (FAILED_CHECK.replace(SCRIPT_PATH, "/data/envs/a/lib/acme/core.py"), False),
        (FAILED_IN_TASK_GROUP, True),
    ],
)
def test_only_an_assert_of_the_script_itself_counts(stderr: str, expected: bool):
    assert seen(1, stderr).check_failed is expected


def test_check_has_to_fail_in_every_run():
    runs = (Run(1, "", FAILED_CHECK, 1), Run(0, "", "", 1))

    assert Observation("1.0", runs).check_failed is False
