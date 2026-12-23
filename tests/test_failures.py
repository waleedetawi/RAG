"""Real connection failures, using ports where nothing is listening."""

from collections.abc import Iterator
from pathlib import Path

import httpx2
import openai
import pytest
from pydantic import SecretStr

from faunagraph.api.app import stream
from faunagraph.config import Settings
from faunagraph.service import Event, Service, explain


@pytest.fixture
def offline(tmp_path: Path) -> Service:
    return Service(
        Settings(
            data_dir=tmp_path,
            qdrant_url="http://127.0.0.1:9",
            neo4j_uri="bolt://127.0.0.1:9",
            openai_api_key=SecretStr("not-a-real-key"),
        )
    )


def test_missing_databases_give_a_clear_message(offline: Service) -> None:
    assert offline.health() == {"graph": False, "passages": False}
    events = list(stream(offline.ask("What eats ants?", [])))
    assert "Text search is not responding" in events[-1]
    assert "127.0.0.1" not in events[-1]


def test_a_half_loaded_graph_is_not_searched(
    offline: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(offline.passages, "count", lambda: 5)
    monkeypatch.setattr(offline.graph, "is_ready", lambda: False)
    events = list(offline.ask("What eats ants?", []))
    assert [event["type"] for event in events] == ["error"]
    assert "still loading" in events[0]["message"]


def test_a_missing_graph_is_named(offline: Service) -> None:
    with pytest.raises(Exception, match=r".") as caught:
        offline.graph.find("ant")
    assert "animal tree is not responding" in explain(caught.value)


def test_a_refused_key_is_explained_without_showing_it() -> None:
    reply = httpx2.Response(401, request=httpx2.Request("POST", "https://api.openai.com"))
    error = openai.AuthenticationError("Incorrect key sk-secret", response=reply, body=None)
    assert "OPENAI_API_KEY" in explain(error)
    assert "sk-secret" not in explain(error)


def test_answers_made_while_a_tool_failed_are_not_saved(
    offline: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(offline.passages, "count", lambda: 5)
    monkeypatch.setattr(offline.graph, "is_ready", lambda: True)
    runs: list[str] = []

    def answer(value: object, run_id: str) -> Iterator[Event]:
        failed = not runs
        runs.append(run_id)
        yield {"type": "result", "status": "answered", "answer": "A", "tool_failed": failed}

    monkeypatch.setattr(offline, "_run", answer)
    for _ in range(3):
        events = list(offline.ask("Who?", []))
        assert "tool_failed" not in events[0]
    assert len(runs) == 2  # Failed, then answered fully, then served from the cache.
