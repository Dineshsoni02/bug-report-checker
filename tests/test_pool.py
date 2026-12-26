import pytest

from bugcheck.claude import Claude
from bugcheck.model import TRIES, Model, ModelError
from bugcheck.pool import Pool, load_models


class FakeModel:
    """Gives a number of answers, and then fails."""

    def __init__(self, name: str, answers: int) -> None:
        self.name = name
        self.answers = answers
        self.asked: list[tuple[list[dict], int]] = []

    def ask(self, messages: list[dict], schema: dict, tries: int) -> dict:
        self.asked.append((messages, tries))
        if self.answers == 0:
            raise ModelError(f"No answer from {self.name}.")
        self.answers -= 1
        return {"from": self.name}


def test_first_model_is_asked_as_long_as_it_answers():
    second = FakeModel("second", 9)
    pool = Pool([FakeModel("first", 2), second])

    assert [pool.ask([], {})["from"] for _ in range(2)] == ["first", "first"]
    assert (pool.name, pool.problems, second.asked) == ("first", [], [])


def test_next_model_carries_on_with_the_same_conversation():
    first, second = FakeModel("first", 1), FakeModel("second", 9)
    pool = Pool([first, second])
    conversation = [{"role": "user", "content": "Hello"}]

    answers = [pool.ask(conversation, {})["from"] for _ in range(3)]

    assert answers == ["first", "second", "second"]
    assert first.asked == [(conversation, 2)] * 2
    assert second.asked == [(conversation, TRIES)] * 2
    assert pool.name == "first and second"
    assert pool.problems == ["No answer from first."]


def test_error_names_every_model_that_failed():
    pool = Pool([FakeModel("first", 0), FakeModel("second", 0)])

    with pytest.raises(ModelError, match="from first. No answer from second."):
        pool.ask([], {})


def test_settings(tmp_path, monkeypatch):
    settings = tmp_path / "bugcheck.toml"
    assert load_models(settings) == []

    settings.write_text(
        """
        [[models]]
        name = "a"
        base_url = "http://a"
        key_variable = "KEY_A"

        [[models]]
        name = "b"
        base_url = "http://b"
        key_variable = "KEY_B"

        [[models]]
        name = "c"
        api = "anthropic"
        key_variable = "KEY_C"
        """
    )
    monkeypatch.setenv("KEY_A", "1")
    monkeypatch.delenv("KEY_B", raising=False)
    monkeypatch.setenv("KEY_C", "3")
    assert load_models(settings) == [Model("a", "http://a", "1"), Claude("c", "3")]
