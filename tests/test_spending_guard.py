from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2 as httpx  # The HTTP library the OpenAI client uses.
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from openai import APITimeoutError, BadRequestError, InternalServerError

from faunagraph.config import Settings
from faunagraph.llm.client import GuardedChat, build_chat
from faunagraph.llm.ledger import BudgetExceededError, Ledger

REQUEST = httpx.Request("POST", "https://example.test")
HELLO = [HumanMessage("hello")]


class FakeModel(BaseChatModel):
    error: Exception | None = None
    usage: Any = None
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages: list[BaseMessage], *_: Any, **__: Any) -> ChatResult:
        self.calls += 1
        if self.error:
            raise self.error
        reply = AIMessage("hi", usage_metadata=self.usage)
        return ChatResult(generations=[ChatGeneration(message=reply)])


def make_ledger(tmp_path: Path, daily: str = "1", total: str = "4") -> Ledger:
    return Ledger(tmp_path / "ledger.sqlite3", Decimal(daily), Decimal(total))


def guard(model: FakeModel, ledger: Ledger) -> GuardedChat:
    return GuardedChat(model, "gpt-6-luna", 100, ledger)


def test_real_usage_replaces_the_reservation(tmp_path: Path) -> None:
    usage = {
        "input_tokens": 1000,
        "output_tokens": 100,
        "total_tokens": 1100,
        "input_token_details": {"cache_read": 400},
    }
    ledger = make_ledger(tmp_path)
    guard(FakeModel(usage=usage), ledger).invoke(HELLO, "test")
    # 600 x 125 + 400 x 10 + 100 x 500 nano-dollars
    assert ledger.spend().total_usd == Decimal("0.000129")


@pytest.mark.parametrize(("daily", "total"), [("0.00001", "4"), ("1", "0.00001")])
def test_no_call_is_made_when_a_limit_could_be_passed(
    tmp_path: Path, daily: str, total: str
) -> None:
    model = FakeModel()
    with pytest.raises(BudgetExceededError):
        guard(model, make_ledger(tmp_path, daily, total)).invoke(HELLO, "test")
    assert model.calls == 0


def test_refused_request_costs_nothing(tmp_path: Path) -> None:
    error = BadRequestError("bad", response=httpx.Response(400, request=REQUEST), body=None)
    ledger = make_ledger(tmp_path)
    with pytest.raises(BadRequestError):
        guard(FakeModel(error=error), ledger).invoke(HELLO, "test")
    assert ledger.spend().total_usd == 0


@pytest.mark.parametrize(
    "error",
    [
        APITimeoutError(REQUEST),
        InternalServerError("down", response=httpx.Response(500, request=REQUEST), body=None),
    ],
)
def test_unknown_outcome_keeps_the_worst_case(tmp_path: Path, error: Exception) -> None:
    ledger = make_ledger(tmp_path)
    with pytest.raises(type(error)):
        guard(FakeModel(error=error), ledger).invoke(HELLO, "test")
    assert ledger.spend().total_usd > 0


def test_missing_usage_keeps_the_worst_case(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path)
    guard(FakeModel(), ledger).invoke(HELLO, "test")
    assert ledger.spend().total_usd > 0


def test_parallel_calls_cannot_pass_the_limit(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, daily="0.000000500")

    def attempt(_: int) -> bool:
        try:
            ledger.reserve("test", "gpt-6-luna", 100)
        except BudgetExceededError:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(attempt, range(20))) == 5


def test_spending_survives_a_restart(tmp_path: Path) -> None:
    make_ledger(tmp_path).reserve("test", "gpt-6-luna", 1000)
    assert make_ledger(tmp_path).spend().total_usd == Decimal("0.000001")


def test_model_without_a_price_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="No price"):
        GuardedChat(FakeModel(), "mystery-model", 100, make_ledger(tmp_path))


def test_key_is_required_and_never_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "")
    with pytest.raises(ValueError, match="OPENAI_API_KEY is empty"):
        build_chat(Settings())
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    assert "not-a-real-key" not in repr(Settings())
