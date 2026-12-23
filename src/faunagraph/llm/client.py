"""The only place in FaunaGraph that makes paid calls."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_openai import ChatOpenAI
from openai import APIStatusError
from pydantic import BaseModel

from faunagraph.config import Settings
from faunagraph.llm.ledger import PRICES, Ledger

# Covers the few tokens OpenAI adds around each message.
MESSAGE_OVERHEAD = 16


class BadReplyError(RuntimeError):
    """The model's reply did not fit the requested shape."""


@dataclass(frozen=True)
class Structured[T: BaseModel]:
    value: T
    cost_nano: int


class GuardedChat:
    """A chat model that cannot be called without going through the ledger."""

    def __init__(self, model: BaseChatModel, name: str, max_output: int, ledger: Ledger) -> None:
        if name not in PRICES:
            raise ValueError(f"No price is recorded for {name}. Add it to PRICES first.")
        self._model = model
        self._name = name
        self._price = PRICES[name]
        self._max_output = max_output
        self._ledger = ledger

    def invoke(self, messages: Sequence[BaseMessage], purpose: str) -> AIMessage:
        reply, _ = self._call(messages, purpose, 0, self._model.invoke)
        return reply

    def ask[T: BaseModel](
        self, messages: Sequence[BaseMessage], purpose: str, shape: type[T]
    ) -> Structured[T]:
        """Get a reply that follows a schema, and what it cost."""
        model = self._model.with_structured_output(shape, method="json_schema", include_raw=True)
        parsed: list[Any] = []

        def run(sent: list[BaseMessage]) -> Any:
            result = model.invoke(sent)
            if not isinstance(result, dict):
                raise TypeError("The model returned an unexpected result.")
            parsed.append(result.get("parsed"))
            return result["raw"]

        # The schema is sent along with the messages and is billed as input.
        extra = 2 * len(json.dumps(shape.model_json_schema()).encode()) + 200
        _, cost = self._call(messages, purpose, extra, run)
        if not isinstance(parsed[0], shape):
            raise BadReplyError("The model's reply did not fit the requested shape.")
        return Structured(parsed[0], cost)

    def _call(
        self,
        messages: Sequence[BaseMessage],
        purpose: str,
        extra: int,
        run: Callable[[list[BaseMessage]], Any],
    ) -> tuple[AIMessage, int]:
        cost = self._worst_case(messages, extra)
        call_id = self._ledger.reserve(purpose, self._name, cost)
        try:
            reply = run(list(messages))
        except APIStatusError as error:
            if 400 <= error.status_code < 500:
                self._ledger.reject(call_id)
            raise
        if not isinstance(reply, AIMessage):
            raise TypeError("The model returned an unexpected message type.")
        usage = reply.usage_metadata
        if usage is not None:
            cached = usage.get("input_token_details", {}).get("cache_read") or 0
            cost = self._price.cost(usage["input_tokens"], usage["output_tokens"], cached)
            self._ledger.settle(
                call_id, cost, usage["input_tokens"], cached, usage["output_tokens"]
            )
        return reply, cost

    def _worst_case(self, messages: Sequence[BaseMessage], extra: int = 0) -> int:
        """A token is at least one byte, so the byte count can never be too low."""
        size = extra
        for message in messages:
            if not isinstance(message.content, str):
                raise TypeError("Only text messages are supported.")
            size += len(message.content.encode()) + MESSAGE_OVERHEAD
        return self._price.cost(size, self._max_output)


def build_chat(settings: Settings, max_output: int = 500) -> GuardedChat:
    if not settings.openai_api_key.get_secret_value().strip():
        raise ValueError("OPENAI_API_KEY is empty. Add it to the .env file.")
    ledger = Ledger(settings.ledger_path, settings.daily_limit_usd, settings.total_limit_usd)
    model = ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.openai_api_key,
        max_completion_tokens=max_output,
        reasoning_effort="none",
        timeout=30,
        max_retries=0,  # A hidden retry would be a paid call the ledger never saw.
    )
    return GuardedChat(model, settings.llm_model, max_output, ledger)
