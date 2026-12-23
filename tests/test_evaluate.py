from typing import Any

import pytest

from faunagraph.evaluate.questions import Question, is_right
from faunagraph.evaluate.run import SETUPS, table


def question(answers: list[str], need: int, category: str = "one fact") -> Question:
    return {
        "id": f"{category}-1",
        "category": category,
        "fame": "",
        "question": "Q?",
        "answers": answers,
        "need": need,
        "target": None,
    }


@pytest.mark.parametrize(
    ("answers", "need", "answer", "right"),
    [
        (["Señorita cat"], 1, "It was a senorita cat [E1].", True),
        (["1,234"], 1, "There are 1234 species [E1].", True),
        (["1234"], 1, "There are 12,345 species.", False),
        (["Lion|Panthera leo"], 1, "It is Panthera leo.", True),
        (["Ant"], 1, "The answer is antelope.", False),
        (["Lion", "Tiger"], 2, "Lion and Tiger [E1].", True),
        (["Lion", "Tiger"], 2, "Only Lion [E1].", False),
    ],
)
def test_names_are_matched_as_whole_words(
    answers: list[str], need: int, answer: str, right: bool
) -> None:
    assert is_right(question(answers, need), True, answer) is right


def test_declining_is_right_only_when_there_is_no_answer() -> None:
    assert is_right(question([], 0), False, "Not found.")
    assert not is_right(question([], 0), True, "It eats fish.")
    assert not is_right(question(["Lion"], 1), False, "I found Lion but cannot say.")


def test_table_counts_wrong_answers_but_not_refusals() -> None:
    base: dict[str, Any] = {"answer": "", "seconds": 1.0, "cost_nano": 200_000}
    rows = []
    for setup in SETUPS:
        rows.append(
            {"id": "one fact-1", "setup": setup, "answered": setup != "agent", "right": False,
             "cited": False, **base}
        )  # fmt: skip
    text = table([question(["Lion"], 1)], rows)
    assert "| Wrong or incomplete answer given | 100% | 100% | 100% | 0% |" in text
    assert "$0.00020" in text
