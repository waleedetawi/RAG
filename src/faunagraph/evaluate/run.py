"""Asks every question in four setups and writes the results table."""

import json
import statistics
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
from langchain_core.messages import HumanMessage, SystemMessage

from faunagraph.agent.checks import citation_problems
from faunagraph.agent.graph import KEEP_PASSAGES
from faunagraph.agent.plan import WRITER, Draft
from faunagraph.evaluate.questions import Question, is_right
from faunagraph.ingest.files import write_json
from faunagraph.llm.client import GuardedChat
from faunagraph.service import Service
from faunagraph.vectors.embedder import Embedder
from faunagraph.vectors.store import Hit, PassageStore

MEMORY = """\
You answer questions about animals from memory. If you do not know, or the thing asked about \
does not exist, set answerable to false. Be direct and brief: at most 150 words, plain text."""
SETUPS = {
    "memory": "Model alone",
    "vector": "Vector search",
    "hybrid": "Hybrid search and reranker",
    "agent": "FaunaGraph agent",
}
Row = dict[str, Any]


def _from_text(chat: GuardedChat, question: str, hits: Sequence[Hit]) -> Row:
    """The same writer as the agent, given only passages."""
    evidence: list[Any] = [
        {"text": hit.text, "title": f"{hit.title}: {hit.section}"} for hit in hits
    ]
    listed = "\n\n".join(f"[E{n}] {e['title']}\n{e['text']}" for n, e in enumerate(evidence, 1))
    text = f"Question: {question}\n\nEvidence:\n{listed}"
    reply = chat.ask([SystemMessage(WRITER), HumanMessage(text)], "eval", Draft)
    draft = reply.value
    cited = draft.answerable and not citation_problems(draft.answer, evidence, question)
    return {
        "answered": draft.answerable,
        "answer": draft.answer,
        "cited": cited,
        "cost_nano": reply.cost_nano,
    }


def _ask(setup: str, question: str, service: Service, chat: GuardedChat) -> Row:
    if setup == "memory":
        reply = chat.ask([SystemMessage(MEMORY), HumanMessage(question)], "eval", Draft)
        draft = reply.value
        return {
            "answered": draft.answerable,
            "answer": draft.answer,
            "cited": False,
            "cost_nano": reply.cost_nano,
        }
    if setup == "vector":
        vector = service.passages.embed_query(question)
        return _from_text(chat, question, service.passages.search_dense(vector, KEEP_PASSAGES))
    if setup == "hybrid":
        hits = service.passages.search(question)
        scores = service.reranker.score(question, [f"{h.title}\n{h.text}" for h in hits])
        order = np.argsort(scores)[::-1][:KEEP_PASSAGES]
        return _from_text(chat, question, [hits[i] for i in order])
    events = list(service.ask(question, [], use_cache=False))
    while events[-1]["type"] == "choice":  # Take the best-known match, as most people would.
        choice = events[-1]
        events = list(service.choose(choice["run_id"], choice["options"][0]["id"]))
    result = events[-1]
    answered = result["status"] == "answered"
    return {
        "answered": answered,
        "answer": result["answer"],
        "status": result["status"],
        "cited": answered,
        "cost_nano": round(result["cost_usd"] * 1e9),
    }


def run(
    questions: Sequence[Question],
    service: Service,
    chat: GuardedChat,
    out: Path,
    log: Callable[[str], None] = print,
) -> list[Row]:
    """Finished answers are saved, so a second run only pays for missing ones."""
    rows: list[Row] = json.loads(out.read_text(encoding="utf-8")) if out.exists() else []
    known = {(row["id"], row["setup"]) for row in rows}
    lock = Lock()
    service.warm_up()

    def one(job: tuple[Question, str]) -> None:
        question, setup = job
        started = time.perf_counter()
        try:
            row = _ask(setup, question["question"], service, chat)
        except Exception as error:
            log(f"{question['id']} {setup}: {type(error).__name__}, will be retried next time")
            return
        row["seconds"] = round(time.perf_counter() - started, 2)
        row["right"] = is_right(question, row["answered"], row["answer"])
        with lock:
            rows.append({"id": question["id"], "setup": setup, **row})
            if len(rows) % 20 == 0:
                write_json(out, rows)
                log(f"{len(rows)} answers")

    jobs = [(q, s) for q in questions for s in SETUPS if (q["id"], s) not in known]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, jobs))
    rows.sort(key=lambda row: (row["id"], row["setup"]))
    write_json(out, rows)
    return rows


def table(questions: Sequence[Question], rows: Sequence[Row]) -> str:
    """Markdown tables for the README."""
    category = {q["id"]: q["category"] for q in questions}
    names = list(dict.fromkeys(category.values()))
    lines = [f"| Questions | {' | '.join(SETUPS.values())} |", "|---|" + "---:|" * len(SETUPS)]

    def rate(chosen: list[Row], key: str) -> str:
        return f"{100 * sum(bool(r[key]) for r in chosen) / len(chosen):.0f}%" if chosen else "-"

    by_setup = {setup: [r for r in rows if r["setup"] == setup] for setup in SETUPS}
    for name in names:
        cells = [
            rate([r for r in by_setup[s] if category.get(r["id"]) == name], "right") for s in SETUPS
        ]
        count = sum(value == name for value in category.values())
        lines.append(f"| {name.capitalize()} ({count}) | {' | '.join(cells)} |")
    for fame in ("well-known", "lesser-known"):
        ids = {q["id"] for q in questions if q["fame"] == fame}
        if ids:
            cells = [rate([r for r in by_setup[s] if r["id"] in ids], "right") for s in SETUPS]
            lines.append(f"| *{fame.capitalize()} animals ({len(ids)})* | {' | '.join(cells)} |")
    lines.append(
        f"| **All ({len(category)})** | "
        + " | ".join(f"**{rate(by_setup[s], 'right')}**" for s in SETUPS)
        + " |"
    )
    wrong = [
        rate([{"x": r["answered"] and not r["right"]} for r in by_setup[s]], "x") for s in SETUPS
    ]
    lines.append(f"| Wrong or incomplete answer given | {' | '.join(wrong)} |")
    answered = {s: [r for r in by_setup[s] if r["answered"]] for s in SETUPS}
    cited = ["none" if s == "memory" else rate(answered[s], "cited") for s in SETUPS]
    lines.append(f"| Answers with every line cited | {' | '.join(cited)} |")
    times = [f"{statistics.median(r['seconds'] for r in by_setup[s]):.1f} s" for s in SETUPS]
    lines.append(f"| Median time | {' | '.join(times)} |")
    costs = [f"${statistics.mean(r['cost_nano'] for r in by_setup[s]) / 1e9:.5f}" for s in SETUPS]
    lines.append(f"| Mean cost | {' | '.join(costs)} |")
    return "\n".join(lines)


def retrieval(questions: Sequence[Question], service: Service, k: int = 10) -> dict[str, float]:
    """How often the right animal is among the first `k` different animals. Free."""
    wanted = [q for q in questions if q["category"] == "description to animal"]
    found = dict.fromkeys(("Vectors only", "Keywords only", "Hybrid", "Hybrid and reranker"), 0)
    for item in wanted:
        text = item["question"]
        store = service.passages
        hybrid = store.search(text, 60)
        scores = service.reranker.score(text, [f"{h.title}\n{h.text}" for h in hybrid])
        results = {
            "Vectors only": store.search(text, 60, using=("dense",)),
            "Keywords only": store.search(text, 60, using=("bm25",)),
            "Hybrid": hybrid,
            "Hybrid and reranker": [hybrid[i] for i in np.argsort(scores)[::-1]],
        }
        for name, hits in results.items():
            found[name] += item["target"] in list(dict.fromkeys(h.animal_id for h in hits))[:k]
    return {name: round(count / len(wanted), 3) for name, count in found.items()}


def index_quality(
    store: PassageStore, embedder: Embedder, queries: Sequence[str], k: int = 10
) -> dict[str, Any]:
    """Compare walking the vector graph with scoring every vector."""
    vectors = [embedder.embed_query(text).tolist() for text in queries]

    def measure(**options: Any) -> tuple[list[set[str]], float]:
        for vector in vectors[:20]:
            store.search_dense(vector, k, **options)
        found, times = [], []
        for vector in vectors:
            started = time.perf_counter()
            hits = store.search_dense(vector, k, **options)
            times.append(1000 * (time.perf_counter() - started))
            found.append({hit.passage_id for hit in hits})
        return found, round(statistics.median(times), 1)

    truth, scan = measure(exact=True)
    result: dict[str, Any] = {"passages": store.count(), "full_scan_ms": scan, "graph": []}
    for ef in (64, 128, 256, 512, 1024):
        found, milliseconds = measure(ef=ef)
        recall = sum(len(a & b) for a, b in zip(found, truth, strict=True)) / (k * len(vectors))
        result["graph"].append({"ef": ef, "recall": round(recall, 4), "ms": milliseconds})
    return result
