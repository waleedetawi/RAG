from collections.abc import Sequence
from typing import Any, cast

import pytest
from langchain_core.messages import BaseMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from faunagraph.agent.checks import citation_problems
from faunagraph.agent.graph import Parts, build_agent
from faunagraph.agent.plan import Draft, Filters, Plan, Step
from faunagraph.graph.store import Candidate, GraphStore, Hidden, spellings
from faunagraph.llm.client import GuardedChat, Structured
from faunagraph.llm.ledger import BudgetExceededError
from faunagraph.tools.evidence import Evidence
from faunagraph.vectors.embedder import Reranker

LION = Candidate("L1", "Lion", "Panthera leo", "species", 200, 10, 12)


def step(tool: str, **changes: Any) -> Step:
    values: dict[str, Any] = {
        "tool": tool, "query": None, "animals": [], "seeking": False, "use_previous": False,
        "filters": None,
    }  # fmt: skip
    return Step(**(values | changes))


def evidence(text: str, kind: str = "facts", animal: str = "L1") -> Evidence:
    return cast(
        Evidence,
        {"kind": kind, "title": "T", "text": text, "sources": [], "ids": [animal], "record": None,
         "data": {}, "score": 1.0},
    )  # fmt: skip


class FakeChat:
    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.sent: list[str] = []

    def ask(self, messages: Sequence[BaseMessage], purpose: str, shape: type) -> Structured[Any]:
        self.sent.append(messages[-1].text)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        assert isinstance(reply, shape)
        return Structured(reply, 100)


class FakeGraph:
    def __init__(self, *options: Candidate) -> None:
        self.options = list(options)

    def find(self, _: str, hidden: Sequence[Hidden] = ()) -> list[Candidate]:
        return [o for o in self.options if not any(h.covers(o.id, o.enter) for h in hidden)]


class FakeReranker:
    def __init__(self, score: float = 5) -> None:
        self.value = score

    def score(self, _: str, texts: Sequence[str]) -> list[float]:
        return [self.value - i for i in range(len(texts))]


class Bench:
    """Runs the agent with recorded tool calls."""

    def __init__(
        self,
        chat: FakeChat,
        options: Sequence[Candidate] = (LION,),
        results: dict[str, Any] | None = None,
        score: float = 5,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.chat = chat
        results = results or {}

        def make(name: str) -> BaseTool:
            def run(**kwargs: Any) -> Any:
                self.calls.append((name, kwargs))
                result = results.get(name, [])
                if isinstance(result, Exception):
                    raise result
                return result

            schema = {"type": "object", "properties": {}, "additionalProperties": True}
            return StructuredTool(name=name, description=name, func=run, args_schema=schema)

        names = ["search_text", "animal_facts", "list_group", "compare_animals"]
        parts = Parts(
            cast(GuardedChat, chat),
            cast(GraphStore, FakeGraph(*options)),
            {name: make(name) for name in names},
            cast(Reranker, FakeReranker(score)),
        )
        self.agent = build_agent(parts, InMemorySaver())
        self.config: Any = {"configurable": {"thread_id": "1"}}

    def ask(self, value: Any = None) -> dict[str, Any]:
        sent: Any = value or {"question": "Q?", "history": []}
        return cast(dict[str, Any], self.agent.invoke(sent, self.config))


def plan(*steps: Step, animals: bool = True) -> Plan:
    return Plan(question="Q?", about_animals=animals, steps=list(steps))


FACTS = step("animal_facts", animals=["lion"])
SEARCH = step("search_text", query="striped cat", seeking=True)
GOOD = Draft(answerable=True, answer="Lions live in Africa [E1].")
BAD = Draft(answerable=True, answer="Lions live in Africa.")


def test_a_named_question_uses_two_model_calls() -> None:
    bench = Bench(FakeChat(plan(FACTS), GOOD), results={"animal_facts": [evidence("Africa")]})
    result = bench.ask()
    assert (result["status"], result["llm_calls"]) == ("answered", 2)
    assert bench.calls[0][1]["animals"] == ["L1"]


def test_facts_can_follow_an_animal_found_from_a_description() -> None:
    follow = step("animal_facts", use_previous=True)
    bench = Bench(
        FakeChat(plan(SEARCH, follow), GOOD),
        results={
            "search_text": [evidence("the animal", "passage", "T7")],
            "animal_facts": [evidence("its facts")],
        },
    )
    assert bench.ask()["status"] == "answered"
    assert [name for name, _ in bench.calls] == ["search_text", "animal_facts"]
    assert bench.calls[1][1]["animals"] == ["T7"]


def test_hidden_animals_cannot_be_found_or_searched() -> None:
    hidden = [{"id": "L1", "enter": 10, "leave": 12}]
    bench = Bench(FakeChat(plan(FACTS)), results={"animal_facts": [evidence("Africa")]})
    result = bench.ask({"question": "Q?", "history": [], "hidden": hidden})
    assert result["status"] == "not_found"
    assert "no animal called lion" in result["answer"]
    assert [name for name, _ in bench.calls] == ["search_text"]
    assert bench.calls[0][1]["hidden"] == [Hidden("L1", 10, 12)]


def test_a_hidden_group_covers_everything_inside_it() -> None:
    ants = Hidden("A1", 100, 200)
    assert ants.covers("A1", 100) and ants.covers("A2", 101) and ants.covers("A3", 200)
    assert not ants.covers("B1", 99) and not ants.covers("B2", 201)


def test_a_list_passes_its_filters_on() -> None:
    filters = Filters(show="species", status="endangered", place=None, extinct=None, count_by=None)
    listed = step("list_group", animals=["lion"], filters=filters)
    bench = Bench(FakeChat(plan(listed), GOOD), results={"list_group": [evidence("x", "list")]})
    assert bench.ask()["status"] == "answered"
    assert bench.calls[0][1]["animal"] == "L1"
    assert bench.calls[0][1]["status"] == "endangered"


def test_never_more_than_three_model_calls() -> None:
    bench = Bench(FakeChat(plan(FACTS), BAD, BAD), results={"animal_facts": [evidence("Africa")]})
    result = bench.ask()
    assert (result["status"], result["llm_calls"]) == ("unverified", 3)
    assert "Africa" not in result["answer"]


def test_one_rewrite_can_fix_missing_citations() -> None:
    bench = Bench(FakeChat(plan(FACTS), BAD, GOOD), results={"animal_facts": [evidence("Africa")]})
    result = bench.ask()
    assert (result["status"], result["llm_calls"]) == ("answered", 3)
    assert "no citation" in bench.chat.sent[-1]


def test_weak_evidence_gets_one_wider_search_then_a_refusal() -> None:
    weak = [evidence("unrelated", "passage")]
    bench = Bench(FakeChat(plan(SEARCH)), results={"search_text": weak}, score=-9)
    result = bench.ask()
    assert (result["status"], result["llm_calls"]) == ("not_found", 1)
    assert len(bench.calls) == 2


def test_an_ambiguous_name_pauses_and_uses_the_choice() -> None:
    other = Candidate("L2", "Lion", "Lion lion", "genus", 150, 20, 22)
    bench = Bench(
        FakeChat(plan(FACTS), GOOD), [LION, other], {"animal_facts": [evidence("Africa")]}
    )
    paused = bench.ask()
    assert [o["id"] for o in paused["__interrupt__"][0].value["options"]] == ["L1", "L2"]
    assert bench.calls == []
    result = bench.ask(Command(resume="L2"))
    assert result["status"] == "answered"
    assert bench.calls[0][1]["animals"] == ["L2"]
    assert result["llm_calls"] == 2


def test_a_clearly_better_known_match_is_used_without_asking() -> None:
    obscure = Candidate("L2", "Lion", "Lion lion", "genus", 3, 20, 22)
    bench = Bench(
        FakeChat(plan(FACTS), GOOD), [LION, obscure], {"animal_facts": [evidence("Africa")]}
    )
    assert "__interrupt__" not in bench.ask()


def test_a_broken_database_is_reported_and_not_called_missing() -> None:
    down = RuntimeError("secret detail")
    bench = Bench(FakeChat(plan(FACTS)), results={"animal_facts": down, "search_text": down})
    result = bench.ask()
    assert result["status"] == "error"
    assert "secret" not in result["answer"]


def test_one_broken_tool_does_not_stop_the_others() -> None:
    bench = Bench(
        FakeChat(plan(SEARCH, FACTS), GOOD),
        results={"search_text": RuntimeError(), "animal_facts": [evidence("Africa")]},
    )
    assert bench.ask()["status"] == "answered"


def test_off_topic_and_budget_stop_early() -> None:
    assert Bench(FakeChat(plan(animals=False))).ask()["status"] == "off_topic"
    assert Bench(FakeChat(BudgetExceededError("limit"))).ask()["status"] == "budget"


@pytest.mark.parametrize(
    ("said", "stored"),
    [("ants", "ant"), ("Wolves", "wolf"), ("butterflies", "butterfly"), ("mice", "mouse"),
     ("foxes", "fox"), ("Darwin's frogs", "darwins frog"), ("octopus", "octopus"),
     ("polar bears", "polar bear"), ("walrus", "walrus")],
)  # fmt: skip
def test_plurals_match_the_stored_name(said: str, stored: str) -> None:
    assert stored in spellings(said)


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("Released in 2000 [E1].", None),
        ("Animals:\n- One [E1]\n- Two [E1]", None),
        ("A 1990s classic [E1].", None),
        ("Released in 2001 [E1].", "years"),
        ("It is great [E7].", "do not exist"),
        ("First [E1].\nSecond.", "no citation"),
        ("", "empty"),
    ],
)
def test_citation_rules(answer: str, problem: str | None) -> None:
    found = citation_problems(answer, [evidence("Released in 2000")], "Q?")
    assert (problem is None and not found) or (problem is not None and problem in found[0])


def test_a_claim_added_after_the_last_citation_is_caught() -> None:
    known = [evidence("A black and white bird that swims.")]
    sneaky = "It is the emperor penguin. [E1] It dives to 500 metres in winter. [No evidence]"
    assert "500 metres" in citation_problems(sneaky, known, "Q?")[0]
    honest = "It is the emperor penguin. [E1] The evidence does not say how deep it dives."
    assert citation_problems(honest, known, "Q?") == []
