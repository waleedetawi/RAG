"""Records real answers, and the database replies their pages need, for the public demo.

The demo is a plain website: it has no server, no database and no API key.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from faunagraph.api.app import create_app
from faunagraph.config import Settings
from faunagraph.service import Service

HOME = Path("web/src/groups.json")


def members_path(animal: str, show: str, filters: dict[str, Any]) -> str:
    """The same address, letter for letter, that the page asks for."""
    query: dict[str, str] = {"show": show}
    for name in ("status", "place"):
        if filters.get(name):
            query[name] = filters[name]
    if filters.get("extinct") is not None:
        query["extinct"] = str(filters["extinct"]).lower()
    return f"/api/animals/{animal}/members?{urlencode(query)}"


def page_lists(animal: dict[str, Any]) -> list[str]:
    """The lists on an animal's own page."""
    shown = []
    if animal["breeds"]:
        shown.append("breeds")
    if animal["parts"] > animal["breeds"]:
        shown.append("groups")
    if animal.get("species"):
        shown.append("species")
    elif animal["parts"] > animal["breeds"] and animal["rank"] not in ("genus", "species"):
        shown.append("genera")
    return shown


def record(
    questions: list[str], service: Service, settings: Settings, log: Callable[[str], None] = print
) -> dict[str, Any]:
    client = TestClient(create_app(service, settings))
    data: dict[str, Any] = {}

    def save(path: str) -> Any:
        if path not in data:
            reply = client.get(path)
            if reply.status_code != 200:
                raise RuntimeError(f"{path} gave {reply.status_code}")
            data[path] = reply.json()
        return data[path]

    def save_animal(animal_id: str) -> None:
        animal = save(f"/api/animals/{animal_id}")
        living = {"extinct": False if animal.get("species") else None}
        for show in page_lists(animal):
            save(members_path(animal_id, show, living))

    recorded = []
    for question in questions:
        events = list(service.ask(question, [], use_cache=False))
        last = events[-1]
        log(f"[{last.get('status', last['type'])}] {question}")
        recorded.append({"question": question, "events": events})
        for item in last.get("evidence", []):
            details = item["data"]
            if item["kind"] == "list" and not details.get("counts"):
                save(members_path(details["group"], details["show"], details))
            for animal_id in item["ids"]:
                save_animal(animal_id)
            if item["record"]:
                save(f"/api/records/{item['record']}")
    save_animal("N")
    for group in json.loads(HOME.read_text(encoding="utf-8")):
        save_animal(group["id"])
    status = save("/api/status")
    data["/api/status"] = {
        name: status[name] for name in ("ready", "passages", "species", "extinct_species")
    }
    return {"questions": recorded, "data": data}
