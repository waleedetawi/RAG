"""Connects the agent to its databases, cache and saved conversations."""

import hashlib
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, cast

import openai
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from neo4j.exceptions import DriverError, Neo4jError
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ApiException, ResponseHandlingException

from faunagraph.agent.graph import Parts, build_agent
from faunagraph.config import Settings
from faunagraph.custom import CustomAnimals
from faunagraph.graph.connect import connect
from faunagraph.graph.store import GraphStore, Hidden, spans
from faunagraph.llm.client import build_chat
from faunagraph.tools.toolbox import make_tools
from faunagraph.vectors.embedder import Embedder, Reranker
from faunagraph.vectors.store import PassageStore

Event = dict[str, Any]
CACHE_VERSION = 1  # Raise this when prompts or tools change, so old answers are not reused.


def explain(error: Exception) -> str:
    """What the user can do about a failure. Never includes the original message."""
    if isinstance(error, DriverError | Neo4jError):
        return "The animal tree is not responding. Check that Docker is running, then try again."
    if isinstance(error, ApiException | ResponseHandlingException):
        return "Text search is not responding. Check that Docker is running, then try again."
    if isinstance(error, openai.AuthenticationError | openai.PermissionDeniedError):
        return "OpenAI refused the API key. Check OPENAI_API_KEY in the .env file."
    if isinstance(error, openai.RateLimitError):
        return "OpenAI is busy, or the account has no credit left. Try again in a minute."
    if isinstance(error, openai.APIError):
        return "OpenAI could not be reached. Try again in a minute."
    return "Something went wrong while answering. Please try again."


class AnswerCache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, result TEXT NOT NULL)"
            )

    @staticmethod
    def key(question: str, version: str) -> str:
        text = " ".join(question.casefold().split())
        return hashlib.sha256(f"{version}\0{text}".encode()).hexdigest()

    def get(self, key: str) -> Event | None:
        with self._lock:
            row = self._db.execute("SELECT result FROM answers WHERE key = ?", (key,)).fetchone()
        return cast(Event, json.loads(row[0])) if row else None

    def put(self, key: str, result: Event) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO answers VALUES (?, ?)", (key, json.dumps(result))
            )


class Service:
    def __init__(self, settings: Settings) -> None:
        self._driver = connect(settings)
        self.graph = GraphStore(self._driver)
        client = QdrantClient(url=settings.qdrant_url, timeout=15)
        embedder = Embedder(settings.embedding_model)
        self.passages = PassageStore(client, embedder)
        self.tools = make_tools(self.graph, self.passages)
        self.custom = CustomAnimals(self._driver, self.graph, self.passages, embedder)
        self.reranker = Reranker()
        self._embedder = embedder
        self._model = settings.llm_model
        self._cache = AnswerCache(settings.data_dir / "cache.sqlite3")
        saver = SqliteSaver(
            sqlite3.connect(settings.data_dir / "conversations.sqlite3", check_same_thread=False)
        )
        self.agent = build_agent(
            Parts(build_chat(settings, max_output=700), self.graph, self.tools, self.reranker),
            saver,
        )

    def close(self) -> None:
        self._driver.close()

    def warm_up(self) -> None:
        """Load the local models before the first question instead of during it."""
        self._embedder.embed_query("warm up")
        self.reranker.score("warm up", ["warm up"])

    def health(self) -> dict[str, bool]:
        checks: dict[str, Callable[[], bool]] = {
            "graph": self.graph.is_ready,
            "passages": lambda: self.passages.count() > 0,
        }
        result = {}
        for name, check in checks.items():
            try:
                result[name] = bool(check())
            except Exception:
                result[name] = False
        return result

    def ask(
        self,
        question: str,
        history: list[dict[str, str]],
        hide: Sequence[str] = (),
        use_cache: bool = True,
    ) -> Iterator[Event]:
        """Yield progress events, then one `result` or `choice` event.

        Animals in `hide` are treated as missing from both databases, for this question only.
        """
        key = AnswerCache.key(question, f"{CACHE_VERSION}:{self._model}:{self.passages.count()}")
        use_cache = use_cache and not history and not hide
        if use_cache and (saved := self._cache.get(key)):
            yield {"type": "result", **saved, "cached": True, "cost_usd": 0.0, "llm_calls": 0}
            return
        if not self.graph.is_ready():
            message = "The animal family tree is still loading. Try again when it has finished."
            yield {"type": "error", "message": message}
            return
        run_id = uuid.uuid4().hex
        hidden = [vars(item) for item in self._hidden(hide)]
        value = {"question": question, "history": history, "hidden": hidden}
        for event in self._run(value, run_id):
            # An answer made while a tool was failing may be incomplete, so it is not kept.
            whole = event["type"] == "result" and not event.pop("tool_failed")
            if whole and event["status"] == "answered" and not history and not hide:
                self._cache.put(key, {k: v for k, v in event.items() if k != "type"})
            yield event

    def _hidden(self, animal_ids: Sequence[str]) -> list[Hidden]:
        rows = [self.graph.animal(animal_id) for animal_id in animal_ids]
        return [part for row in rows if row for part in spans(row)]

    def choose(self, run_id: str, animal_id: str) -> Iterator[Event]:
        """Continue a run that paused to ask which animal was meant."""
        config: Any = {"configurable": {"thread_id": run_id}}
        waiting = self.agent.get_state(config).interrupts
        options = {option["id"] for item in waiting for option in item.value["options"]}
        if animal_id not in options:
            raise ValueError("This question is not waiting for that choice.")
        for event in self._run(Command(resume=animal_id), run_id):
            event.pop("tool_failed", None)
            yield event

    def _run(self, value: Any, run_id: str) -> Iterator[Event]:
        config: Any = {"configurable": {"thread_id": run_id}}
        started = time.perf_counter()
        for mode, chunk in self.agent.stream(value, config, stream_mode=["custom", "updates"]):
            if mode == "custom":
                yield {"type": "step", **cast(Event, chunk)}
        snapshot = self.agent.get_state(config)
        if snapshot.interrupts:
            yield {"type": "choice", "run_id": run_id, **snapshot.interrupts[0].value}
            return
        state = snapshot.values
        yield {
            "type": "result",
            "run_id": run_id,
            "status": state["status"],
            "answer": state["answer"],
            "evidence": state.get("evidence", []),
            "llm_calls": state.get("llm_calls", 0),
            "cost_usd": state.get("cost_nano", 0) / 1e9,
            "seconds": round(time.perf_counter() - started, 2),
            "cached": False,
            "hidden": sorted({item["id"] for item in state.get("hidden", [])}),
            "model": self._model,
            "tool_failed": any(entry["error"] for entry in state.get("found", [])),
        }
