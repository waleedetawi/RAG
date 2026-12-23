"""Runs the real OpenAI client against a local stand-in, so nothing is paid for."""

import json
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from faunagraph.config import Settings
from faunagraph.llm.client import build_chat
from faunagraph.llm.ledger import Ledger

REPLY = {
    "id": "x",
    "object": "chat.completion",
    "created": 0,
    "model": "gpt-6-luna",
    "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hi"}}
    ],
    "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
}


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            seen.append({"path": self.path, **json.loads(body)})
            payload = json.dumps(REPLY).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    yield seen
    server.shutdown()
    server.server_close()


def test_request_is_capped_and_its_cost_is_recorded(
    requests: list[dict[str, Any]], tmp_path: Path
) -> None:
    settings = Settings(data_dir=tmp_path)
    reply = build_chat(settings, max_output=50).invoke([HumanMessage("Hello")], "test")

    assert reply.text == "Hi"
    assert len(requests) == 1
    sent = requests[0]
    assert sent["path"] == "/v1/chat/completions"
    assert sent["model"] == "gpt-6-luna"
    assert sent["reasoning_effort"] == "none"
    assert sent["max_completion_tokens"] == 50
    # 10 x 125 + 2 x 500 nano-dollars
    ledger = Ledger(settings.ledger_path, Decimal(1), Decimal(1))
    assert ledger.spend().total_usd == Decimal("0.00000225")
