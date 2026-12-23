"""The LangGraph orchestrator.

guard -> planner -> resolve -> tools (in parallel, up to two rounds) -> rank -> gate
      -> writer -> check -> done, with one wider search and one rewrite at most.
"""

import operator
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, Send, interrupt

from faunagraph.agent.checks import citation_problems
from faunagraph.agent.plan import PLANNER, WRITER, Draft, Plan, Step
from faunagraph.graph.store import Candidate, GraphStore, Hidden
from faunagraph.llm.client import BadReplyError, GuardedChat
from faunagraph.llm.ledger import BudgetExceededError
from faunagraph.tools.evidence import Evidence
from faunagraph.vectors.embedder import Reranker

MAX_LLM_CALLS = 3
MAX_STEPS = 4
KEEP_PASSAGES = 6
FOLLOW = 3  # The best text match is not always the right animal, so look up a few.
EVIDENCE_CHARS = 2600  # Enough for a list of 40 names.
MIN_SCORE = -4.0  # Reranker score below which a passage is treated as unrelated.
Status = Literal["answered", "not_found", "off_topic", "unverified", "budget", "error"]


class Work(TypedDict):
    """One tool call. `animals` are the resolved names, in order."""

    index: int
    step: dict[str, Any]
    animals: list[str]
    hidden: list[dict[str, Any]]


class Found(TypedDict):
    index: int
    evidence: list[Evidence]
    error: str | None


class State(TypedDict, total=False):
    question: str
    history: list[dict[str, str]]
    hidden: list[dict[str, Any]]
    plan: dict[str, Any]
    work: list[Work]
    round: int
    found: Annotated[list[Found], operator.add]
    notes: Annotated[list[str], operator.add]
    evidence: list[Evidence]
    widened: bool
    answer: str
    problems: list[str]
    status: Status
    llm_calls: Annotated[int, operator.add]
    cost_nano: Annotated[int, operator.add]


@dataclass(frozen=True)
class Parts:
    chat: GuardedChat
    graph: GraphStore
    tools: dict[str, BaseTool]
    reranker: Reranker


def hidden_of(items: list[dict[str, Any]]) -> list[Hidden]:
    return [Hidden(**item) for item in items]


def is_ambiguous(options: list[Candidate]) -> bool:
    """True when two well-matched names are similarly well known."""
    if len(options) < 2:
        return False
    first, second = options[0], options[1]
    return first.name.casefold() == second.name.casefold() and (
        second.popularity >= 0.6 * first.popularity and second.popularity >= 5
    )


def emit(node: str, detail: str, started: float, **extra: Any) -> None:
    milliseconds = round((time.perf_counter() - started) * 1000)
    get_stream_writer()({"node": node, "detail": detail, "ms": milliseconds, **extra})


class Agent:
    def __init__(self, parts: Parts) -> None:
        self._parts = parts

    # --- Control ----------------------------------------------------------------------

    def planner(self, state: State) -> Command[Literal["resolve", "finish"]]:
        started = time.perf_counter()
        history = "\n".join(
            f"User: {turn['question']}\nAnswer: {turn['answer'][:400]}"
            for turn in state.get("history", [])[-2:]
        )
        text = f"Earlier conversation:\n{history or 'none'}\n\nQuestion: {state['question']}"
        try:
            reply = self._parts.chat.ask(
                [SystemMessage(PLANNER), HumanMessage(text)], "planner", Plan
            )
        except BudgetExceededError as error:
            return Command(goto="finish", update={"status": "budget", "answer": str(error)})
        plan = reply.value
        used = {"llm_calls": 1, "cost_nano": reply.cost_nano}
        if not plan.about_animals or not plan.steps:
            emit("planner", "Not a question about animals", started)
            answer = "I can only answer questions about animals."
            return Command(goto="finish", update={**used, "status": "off_topic", "answer": answer})
        steps = plan.steps[:MAX_STEPS]
        steps[0].use_previous = False
        emit("planner", " + ".join(step.tool for step in steps), started)
        plan = plan.model_copy(update={"steps": steps})
        return Command(goto="resolve", update={**used, "plan": plan.model_dump(), "round": 1})

    def resolve(self, state: State) -> dict[str, Any]:
        """Turn names into IDs. Pauses to ask the user when a name is ambiguous."""
        started = time.perf_counter()
        plan = Plan.model_validate(state["plan"])
        hidden = state.get("hidden", [])
        work: list[Work] = []
        notes: list[str] = []
        names: list[str] = []
        chosen: dict[str, Candidate | None] = {}
        for index, step in enumerate(plan.steps):
            animals: list[str] = []
            missing = False
            for name in step.animals:
                key = name.casefold()
                if key not in chosen:
                    chosen[key] = self._pick(name, hidden_of(hidden))
                    if chosen[key] is None:
                        notes.append(f"The database has no animal called {name}.")
                match = chosen[key]
                if match is None:
                    missing = True
                else:
                    animals.append(match.id)
                    names.append(match.label)
            if missing and step.tool != "search_text":
                continue
            work.append(
                {"index": index, "step": step.model_dump(), "animals": animals, "hidden": hidden}
            )
        if names or notes:
            emit("resolve", ", ".join(dict.fromkeys(names)) or notes[0], started)
        return {"work": work, "notes": notes}

    def _pick(self, name: str, hidden: list[Hidden]) -> Candidate | None:
        options = self._parts.graph.find(name, hidden)
        if not options:
            return None
        if is_ambiguous(options):
            picked = interrupt(
                {
                    "question": f"Which {name} do you mean?",
                    "options": [{"id": o.id, "label": o.label} for o in options],
                }
            )
            return next((o for o in options if o.id == picked), options[0])
        return options[0]

    def fan_out(self, state: State) -> list[Send] | str:
        """Send this round's independent steps to the tools side by side."""
        later = state["round"] > 1
        chosen = [item for item in state["work"] if item["step"]["use_previous"] is later]
        if later:
            previous = self._previous_ids(state)
            chosen = [{**item, "animals": previous} for item in chosen] if previous else []
        return [Send("run_tool", item) for item in chosen] or "rank"

    def _previous_ids(self, state: State) -> list[str]:
        """The best matches of the round before, without repeats."""
        first = [item for item in state["found"] if item["evidence"]]
        for item in sorted(first, key=lambda entry: entry["index"], reverse=True):
            step = state["plan"]["steps"][item["index"]]
            ids = [animal for evidence in item["evidence"] for animal in evidence["ids"]]
            limit = FOLLOW if step["tool"] == "search_text" else 10
            return list(dict.fromkeys(ids))[:limit]
        return []

    def next_round(self, state: State) -> dict[str, Any]:
        return {"round": state["round"] + 1}

    def after_round(self, state: State) -> list[Send] | str:
        return self.fan_out(state) if state["round"] == 2 else "rank"

    # --- Tools ------------------------------------------------------------------------

    def run_tool(self, work: Work) -> dict[str, Any]:
        started = time.perf_counter()
        step = Step.model_validate(work["step"])
        try:
            evidence = self._call(step, work["animals"], hidden_of(work["hidden"]))
        except Exception as error:  # One broken tool must not end the run.
            emit("tool", f"{step.tool} failed", started, tool=step.tool)
            failed = f"{step.tool}: {type(error).__name__}"
            return {"found": [{"index": work["index"], "evidence": [], "error": failed}]}
        emit("tool", f"{step.tool}: {len(evidence)} results", started, tool=step.tool)
        return {"found": [{"index": work["index"], "evidence": evidence, "error": None}]}

    def _call(self, step: Step, animals: list[str], hidden: list[Hidden]) -> list[Evidence]:
        tool = self._parts.tools[step.tool]
        arguments: dict[str, Any]
        if step.tool == "search_text":
            query = step.query or ""
            found: list[Evidence] = tool.invoke(
                {"query": query, "animals": animals or None, "hidden": hidden}
            )
            ranked = self._reranked(query, found)
            # These animals are known to be right, so a low score is no reason to drop them.
            for item in ranked if animals else []:
                if item["ids"][0] in animals:
                    item["score"] = max(item["score"], MIN_SCORE + 0.01)
            return ranked
        if step.tool == "animal_facts":
            arguments = {"animals": animals}
        elif step.tool == "compare_animals":
            if len(animals) < 2:
                return []
            arguments = {"first": animals[0], "second": animals[1]}
        else:
            if not animals:
                return []
            filters = step.filters.model_dump() if step.filters else {}
            arguments = {"animal": animals[0], **filters, "hidden": hidden}
        result: list[Evidence] = tool.invoke(arguments)
        return result

    def _reranked(self, query: str, found: list[Evidence]) -> list[Evidence]:
        texts = [f"{item['title']}\n{item['text']}" for item in found]
        scores = self._parts.reranker.score(query, texts)
        for item, score in zip(found, scores, strict=True):
            item["score"] = score
        return sorted(found, key=lambda item: item["score"], reverse=True)

    # --- Evidence ---------------------------------------------------------------------

    def rank(self, state: State) -> dict[str, Any]:
        """Keep every exact fact, then the best passages."""
        started = time.perf_counter()
        items = [item for entry in state.get("found", []) for item in entry["evidence"]]
        exact = [item for item in items if item["kind"] != "passage"]
        text = [item for item in items if item["kind"] == "passage" and item["score"] > MIN_SCORE]
        text.sort(key=lambda item: item["score"], reverse=True)
        unique = {item["text"]: item for item in [*exact[:10], *text[:KEEP_PASSAGES]]}
        evidence = list(unique.values())
        emit("rank", f"Kept {len(evidence)} of {len(items)} results", started)
        return {"evidence": evidence}

    def gate(self, state: State) -> Command[Literal["widen", "writer", "finish"]]:
        if state["evidence"]:
            return Command(goto="writer")
        if not state.get("widened"):
            return Command(goto="widen")
        errors = [entry["error"] for entry in state.get("found", []) if entry["error"]]
        if errors:
            answer = "Part of the animal database is not responding. Please try again shortly."
            return Command(goto="finish", update={"status": "error", "answer": answer})
        answer = " ".join([*state.get("notes", []), "I could not find an answer in the database."])
        return Command(goto="finish", update={"status": "not_found", "answer": answer})

    def widen(self, state: State) -> dict[str, Any]:
        """One broader text search over everything, without another model call."""
        started = time.perf_counter()
        question = state["plan"]["question"]
        index = len(state["plan"]["steps"])
        try:
            found = self._parts.tools["search_text"].invoke(
                {"query": question, "hidden": hidden_of(state.get("hidden", []))}
            )
            evidence, error = self._reranked(question, found), None
        except Exception as problem:
            evidence, error = [], f"search_text: {type(problem).__name__}"
        emit("widen", f"Wider search: {len(evidence)} results", started)
        return {
            "widened": True,
            "found": [{"index": index, "evidence": evidence, "error": error}],
        }

    # --- Answer -----------------------------------------------------------------------

    def writer(self, state: State) -> Command[Literal["check", "finish"]]:
        started = time.perf_counter()
        evidence = "\n\n".join(
            f"[E{number}] {item['title']}\n{item['text'][:EVIDENCE_CHARS]}"
            for number, item in enumerate(state["evidence"], 1)
        )
        notes = "\n".join(state.get("notes", []))
        text = f"Question: {state['plan']['question']}\n\nEvidence:\n{evidence}"
        if notes:
            text += f"\n\nDatabase notes:\n{notes}"
        if problems := state.get("problems"):
            text += (
                f"\n\nYour previous answer was rejected:\n{state['answer']}\n"
                f"Fix these problems: {' '.join(problems)}"
            )
        try:
            reply = self._parts.chat.ask(
                [SystemMessage(WRITER), HumanMessage(text)], "writer", Draft
            )
        except BudgetExceededError as error:
            return Command(goto="finish", update={"status": "budget", "answer": str(error)})
        except BadReplyError:
            answer = "The answer could not be written properly. Please try again."
            return Command(
                goto="finish", update={"status": "error", "answer": answer, "llm_calls": 1}
            )
        draft = reply.value.answer.strip()
        used = {"llm_calls": 1, "cost_nano": reply.cost_nano, "answer": draft}
        if not reply.value.answerable:
            emit("writer", "The evidence does not answer this", started)
            answer = re.sub(r"\s*\[E\d+\]", "", draft)
            return Command(goto="finish", update={**used, "status": "not_found", "answer": answer})
        emit("writer", "Rewrote the answer" if state.get("problems") else "Wrote a draft", started)
        return Command(goto="check", update=used)

    def check(self, state: State) -> Command[Literal["writer", "finish"]]:
        started = time.perf_counter()
        problems = citation_problems(state["answer"], state["evidence"], state["plan"]["question"])
        if not problems:
            emit("check", "Every line is cited", started)
            return Command(goto="finish", update={"status": "answered", "problems": []})
        emit("check", problems[0], started)
        if state.get("problems") or state["llm_calls"] >= MAX_LLM_CALLS:
            answer = (
                "I found related evidence but could not write an answer that it fully supports."
            )
            return Command(goto="finish", update={"status": "unverified", "answer": answer})
        return Command(goto="writer", update={"problems": problems})

    def finish(self, _: State) -> dict[str, Any]:
        return {}


def build_agent(
    parts: Parts, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledStateGraph[State, None, State, State]:
    agent = Agent(parts)
    graph = StateGraph(State)
    nodes: dict[str, Callable[..., Any]] = {
        "planner": agent.planner,
        "resolve": agent.resolve,
        "run_tool": agent.run_tool,
        "next_round": agent.next_round,
        "rank": agent.rank,
        "gate": agent.gate,
        "widen": agent.widen,
        "writer": agent.writer,
        "check": agent.check,
        "finish": agent.finish,
    }
    for name, node in nodes.items():
        graph.add_node(name, node)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("resolve", agent.fan_out, ["run_tool", "rank"])
    graph.add_edge("run_tool", "next_round")
    graph.add_conditional_edges("next_round", agent.after_round, ["run_tool", "rank"])
    graph.add_edge("rank", "gate")
    graph.add_edge("widen", "rank")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
