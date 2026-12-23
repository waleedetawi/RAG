import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from faunagraph.api.app import create_app
from faunagraph.config import Settings
from faunagraph.custom import CustomAnimalError
from faunagraph.service import AnswerCache, Service

RUN = "0" * 32


class FakePassages:
    def count(self) -> int:
        return 5

    def record(self, passage_id: str) -> dict[str, Any] | None:
        return {"passage_id": passage_id, "text": "Stored."} if passage_id == "Q1-0" else None


class FakeGraph:
    def animal(self, animal_id: str) -> dict[str, Any] | None:
        row = {"id": "L1", "name": "Lion", "qid": "Q1", "has_article": True}
        return row if animal_id == "L1" else None

    def members(self, group: Any, show: str, *rest: Any) -> tuple[int, list[Any]]:
        self.asked = (show, *rest)
        return 1, [{"id": "L2"}]

    def totals(self) -> dict[str, int]:
        return {"species": 9, "extinct_species": 1}


class FakeCustom:
    def add(self, name: str, group: str, description: str) -> dict[str, Any]:
        if group == "nothing":
            raise CustomAnimalError("The database has no group called nothing.")
        return {"id": "custom-1", "name": name}

    def remove(self, animal_id: str) -> bool:
        return animal_id == "custom-1"

    def all(self) -> list[Any]:
        return []


class FakeService:
    passages = FakePassages()
    graph = FakeGraph()
    custom = FakeCustom()

    def __init__(self) -> None:
        self.asked: list[tuple[str, list[Any], list[str]]] = []
        self.fail = False

    def ask(self, question: str, history: list[Any], hide: list[str]) -> Iterator[dict[str, Any]]:
        self.asked.append((question, history, hide))
        yield {"type": "step", "node": "planner", "detail": "x", "ms": 1}
        if self.fail:
            raise RuntimeError("password=hunter2")
        yield {"type": "result", "status": "answered", "answer": "Señor ant [E1]."}

    def choose(self, run_id: str, animal_id: str) -> Iterator[dict[str, Any]]:
        if animal_id != "L1":
            raise ValueError("This question is not waiting for that choice.")
        yield {"type": "result", "status": "answered", "answer": "ok"}

    def health(self) -> dict[str, bool]:
        return {"graph": True, "passages": False}


@pytest.fixture
def service() -> FakeService:
    return FakeService()


@pytest.fixture
def client(service: FakeService, tmp_path: Path) -> TestClient:
    return TestClient(create_app(cast(Service, service), Settings(data_dir=tmp_path)))


def events(text: str) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def test_answers_are_streamed(client: TestClient, service: FakeService) -> None:
    reply = client.post("/api/ask", json={"question": "  Who?  "})
    assert reply.headers["content-type"].startswith("text/event-stream")
    assert [event["type"] for event in events(reply.text)] == ["step", "result"]
    assert service.asked == [("Who?", [], [])]


@pytest.mark.parametrize(
    "body",
    [{}, {"question": "   "}, {"question": "x" * 501}, {"question": 5},
     {"question": "x", "history": [{"question": "a", "answer": "b"}] * 7},
     {"question": "x", "hide": ["L1\" OR 1=1"]}, {"question": "x", "hide": ["a"] * 21}],
)  # fmt: skip
def test_bad_questions_are_refused(
    client: TestClient, service: FakeService, body: dict[str, Any]
) -> None:
    assert client.post("/api/ask", json=body).status_code == 422
    assert service.asked == []


def test_failures_never_show_internal_details(client: TestClient, service: FakeService) -> None:
    service.fail = True
    reply = client.post("/api/ask", json={"question": "Who?"})
    assert events(reply.text)[-1]["type"] == "error"
    assert "hunter2" not in reply.text


def test_choices_are_checked(client: TestClient) -> None:
    good = client.post("/api/choose", json={"run_id": RUN, "animal_id": "L1"})
    assert events(good.text)[0]["answer"] == "ok"
    assert client.post("/api/choose", json={"run_id": RUN, "animal_id": "L2"}).status_code == 409
    assert client.post("/api/choose", json={"run_id": "../x", "animal_id": "L1"}).status_code == 422


def test_too_many_questions_are_slowed_down(client: TestClient) -> None:
    codes = [client.post("/api/ask", json={"question": "Who?"}).status_code for _ in range(21)]
    assert codes == [200] * 20 + [429]


def test_status_shows_spending_and_no_secrets(client: TestClient) -> None:
    body = client.get("/api/status").json()
    assert body["ready"] == {"graph": True, "passages": False}
    assert body["spent_today_usd"] == 0
    assert not {"key", "password"} & set(json.dumps(body).lower().split('"'))


def test_cache_ignores_spacing_and_case_but_not_the_data_version(tmp_path: Path) -> None:
    cache = AnswerCache(tmp_path / "cache.sqlite3")
    cache.put(cache.key("What  eats ANTS?", "1"), {"answer": "x"})
    assert cache.get(cache.key("what eats ants?", "1")) == {"answer": "x"}
    assert cache.get(cache.key("what eats ants?", "2")) is None


def test_browsers_check_for_a_newer_page(
    service: FakeService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "index.html").write_text("<title>FaunaGraph</title>", encoding="utf-8")
    monkeypatch.setattr("faunagraph.api.app.WEB", tmp_path)
    client = TestClient(create_app(cast(Service, service), Settings(data_dir=tmp_path)))
    page = client.get("/")
    assert "FaunaGraph" in page.text
    assert page.headers["Cache-Control"] == "no-cache"


def test_an_animal_comes_with_its_stored_description(client: TestClient) -> None:
    body = client.get("/api/animals/L1").json()
    assert (body["name"], body["about"]["text"]) == ("Lion", "Stored.")
    assert client.get("/api/animals/L9").status_code == 404
    assert client.get("/api/records/Q1-0").json()["text"] == "Stored."
    assert client.get("/api/records/Q9-0").status_code == 404


def test_list_filters_are_checked_and_passed_on(client: TestClient, service: FakeService) -> None:
    url = "/api/animals/L1/members"
    reply = client.get(url, params={"show": "species", "status": "endangered", "offset": 50})
    assert reply.json() == {"total": 1, "rows": [{"id": "L2"}]}
    assert service.graph.asked == ("species", "endangered", None, None, None, 50, 50)
    for bad in ({"show": "secrets"}, {"status": "x"}, {"offset": -1}, {"limit": 5000}):
        assert client.get(url, params=bad).status_code == 422


def test_animals_can_be_added_and_only_those_removed(client: TestClient) -> None:
    animal = {"name": "Office ant", "group": "ant", "description": "It drinks only cold coffee."}
    assert client.post("/api/custom", json=animal).json()["id"] == "custom-1"
    assert client.post("/api/custom", json=animal | {"group": "nothing"}).status_code == 409
    assert client.post("/api/custom", json=animal | {"description": "short"}).status_code == 422
    assert client.delete("/api/custom/custom-1").json() == {"removed": True}
    assert client.delete("/api/custom/L1").status_code == 404
