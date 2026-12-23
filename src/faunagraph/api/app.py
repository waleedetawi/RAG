"""The HTTP API. Answers are streamed as server-sent events."""

import json
import logging
import time
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from faunagraph.config import Settings
from faunagraph.custom import CustomAnimalError
from faunagraph.graph.relations import Show, Status
from faunagraph.llm.ledger import Ledger
from faunagraph.service import Event, Service, explain

log = logging.getLogger("faunagraph")
WEB = Path("web/dist")


class WebFiles(StaticFiles):
    """Makes browsers check for a newer page, so a rebuild shows up at once."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

AnimalId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,40}$")]


class Turn(BaseModel):
    question: Annotated[str, StringConstraints(max_length=500)]
    answer: Annotated[str, StringConstraints(max_length=4000)]


class Ask(BaseModel):
    question: Text
    history: list[Turn] = Field(default_factory=list, max_length=6)
    hide: list[AnimalId] = Field(default_factory=list, max_length=20)


class Choose(BaseModel):
    run_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
    animal_id: AnimalId


class NewAnimal(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=60)]
    group: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=20, max_length=900)
    ]


class RateLimit:
    """At most `limit` requests per client in each window."""

    def __init__(self, limit: int, seconds: float) -> None:
        self._limit, self._seconds = limit, seconds
        self._seen: dict[str, deque[float]] = {}
        self._lock = Lock()

    def __call__(self, request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with self._lock:
            for other in [c for c, times in self._seen.items() if now - times[-1] > self._seconds]:
                del self._seen[other]
            times = self._seen.setdefault(client, deque())
            while times and now - times[0] > self._seconds:
                times.popleft()
            if len(times) >= self._limit:
                raise HTTPException(429, "Too many questions. Please wait a minute.")
            times.append(now)


def stream(events: Iterator[Event]) -> Iterator[str]:
    """Problems after the stream has started are sent as an event, without internal details."""
    try:
        for event in events:
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    except Exception as error:
        log.exception("A question failed")
        message = explain(error)
        yield f"data: {json.dumps({'type': 'error', 'message': message})}\n\n"


def create_app(service: Service | None = None, settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    holder: dict[str, Any] = {"service": service}

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if holder["service"] is None:
            own = Service(settings)
            holder["service"] = own
            own.warm_up()
            yield
            own.close()
        else:
            yield

    app = FastAPI(title="FaunaGraph", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    limit = RateLimit(20, 60)

    def respond(events: Iterator[Event]) -> StreamingResponse:
        headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        return StreamingResponse(stream(events), media_type="text/event-stream", headers=headers)

    @app.post("/api/ask", dependencies=[Depends(limit)])
    def ask(body: Ask) -> StreamingResponse:
        history = [turn.model_dump() for turn in body.history]
        return respond(holder["service"].ask(body.question, history, body.hide))

    @app.post("/api/choose", dependencies=[Depends(limit)])
    def choose(body: Choose) -> StreamingResponse:
        events = holder["service"].choose(body.run_id, body.animal_id)
        try:
            first = next(events)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return respond(_with_first(first, events))

    @app.get("/api/animals/{animal_id}")
    def animal(animal_id: AnimalId) -> dict[str, Any]:
        """Everything stored about one animal. No model is involved."""
        row: dict[str, Any] | None = holder["service"].graph.animal(animal_id)
        if row is None:
            raise HTTPException(404, "This animal is not in the database.")
        first = f"{animal_id if row.get('source') == 'You' else row.get('qid')}-0"
        about = holder["service"].passages.record(first) if row.get("has_article") else None
        return {**row, "about": about}

    @app.get("/api/animals/{animal_id}/members")
    def members(
        animal_id: AnimalId,
        show: Show = "species",
        status: Status | None = None,
        place: Annotated[str | None, Query(max_length=80)] = None,
        extinct: bool | None = None,
        text: Annotated[str | None, Query(max_length=80)] = None,
        offset: Annotated[int, Query(ge=0, le=2_000_000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> dict[str, Any]:
        """One page of the complete list, straight from the database. No model is involved."""
        graph = holder["service"].graph
        row = graph.animal(animal_id)
        if row is None:
            raise HTTPException(404, "This animal is not in the database.")
        total, rows = graph.members(row, show, status, place, extinct, text, offset, limit)
        return {"total": total, "rows": rows}

    @app.get("/api/records/{passage_id}")
    def record(
        passage_id: Annotated[str, PathParam(pattern=r"^[A-Za-z0-9-]{1,60}$")],
    ) -> dict[str, Any]:
        """A stored record exactly as it is in the vector database."""
        found: dict[str, Any] | None = holder["service"].passages.record(passage_id)
        if found is None:
            raise HTTPException(404, "This record is not in the database.")
        return found

    @app.get("/api/custom")
    def custom_animals() -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = holder["service"].custom.all()
        return rows

    @app.post("/api/custom", dependencies=[Depends(limit)])
    def add_animal(body: NewAnimal) -> dict[str, Any]:
        try:
            made: dict[str, Any] = holder["service"].custom.add(
                body.name, body.group, body.description
            )
        except CustomAnimalError as error:
            raise HTTPException(409, str(error)) from error
        return made

    @app.delete("/api/custom/{animal_id}")
    def remove_animal(animal_id: AnimalId) -> dict[str, bool]:
        if not holder["service"].custom.remove(animal_id):
            raise HTTPException(404, "This animal is not one you added.")
        return {"removed": True}

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        ledger = Ledger(settings.ledger_path, settings.daily_limit_usd, settings.total_limit_usd)
        spend = ledger.spend()
        return {
            "ready": holder["service"].health(),
            "passages": _count(holder["service"]),
            **_totals(holder["service"]),
            "model": settings.llm_model,
            "spent_today_usd": float(spend.today_usd),
            "daily_limit_usd": float(settings.daily_limit_usd),
        }

    if WEB.is_dir():
        app.mount("/", WebFiles(directory=WEB, html=True), name="web")
    return app


def _with_first(first: Event, rest: Iterator[Event]) -> Iterator[Event]:
    yield first
    yield from rest


def _count(service: Service) -> int:
    try:
        return service.passages.count()
    except Exception:
        return 0


def _totals(service: Service) -> dict[str, int]:
    try:
        return service.graph.totals()
    except Exception:
        return {"species": 0, "extinct_species": 0}
