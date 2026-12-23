"""Records what every paid call costs and refuses calls that could pass a limit.

Money is stored as whole nano-dollars, so sums are exact. The worst-case cost is reserved
before a call and replaced by the real cost afterwards. A call whose outcome is unknown
keeps its full reservation, because it may still have been billed.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

NANO = Decimal(1_000_000_000)

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'rejected')),
    cost_nano INTEGER NOT NULL CHECK (cost_nano >= 0),
    input_tokens INTEGER,
    cached_tokens INTEGER,
    output_tokens INTEGER
)
"""


class BudgetExceededError(RuntimeError):
    """The call was not made because it could have passed a spending limit."""


@dataclass(frozen=True)
class Price:
    """Nano-dollars per token. One dollar per million tokens is 1,000 nano-dollars each."""

    input: int
    cached_input: int
    output: int

    def cost(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> int:
        fresh = input_tokens - cached_tokens
        return fresh * self.input + cached_tokens * self.cached_input + output_tokens * self.output


# Input uses the cache-write rate ($0.125), the most an input token can cost at this tier.
# Checked against OpenAI's gpt-6-luna model page on 2026-12-22.
PRICES = {"gpt-6-luna": Price(input=125, cached_input=10, output=500)}


@dataclass(frozen=True)
class Spend:
    today_usd: Decimal
    total_usd: Decimal
    calls: int


class Ledger:
    def __init__(self, path: Path, daily_limit_usd: Decimal, total_limit_usd: Decimal) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._daily_limit = int(daily_limit_usd * NANO)
        self._total_limit = int(total_limit_usd * NANO)
        with self._connect() as db:
            db.execute(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=10, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    @staticmethod
    def _totals(db: sqlite3.Connection) -> tuple[int, int, int]:
        today = datetime.now(UTC).date().isoformat()
        row = db.execute(
            "SELECT COALESCE(SUM(CASE WHEN substr(created_at, 1, 10) = ? THEN cost_nano END), 0),"
            " COALESCE(SUM(cost_nano), 0), COUNT(*) FROM calls",
            (today,),
        ).fetchone()
        return int(row[0]), int(row[1]), int(row[2])

    def reserve(self, purpose: str, model: str, worst_case_nano: int) -> int:
        """Set aside the worst-case cost, or raise. Checking and saving are one transaction."""
        with self._connect() as db:
            today, total, _ = self._totals(db)
            if today + worst_case_nano > self._daily_limit:
                raise BudgetExceededError("Daily spending limit reached. No call was made.")
            if total + worst_case_nano > self._total_limit:
                raise BudgetExceededError("Total spending limit reached. No call was made.")
            cursor = db.execute(
                "INSERT INTO calls (created_at, purpose, model, status, cost_nano)"
                " VALUES (?, ?, ?, 'reserved', ?)",
                (datetime.now(UTC).isoformat(), purpose, model, worst_case_nano),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("The spending record was not saved.")
            return cursor.lastrowid

    def settle(
        self,
        call_id: int,
        cost_nano: int,
        input_tokens: int,
        cached_tokens: int,
        output_tokens: int,
    ) -> None:
        self._finish(
            "UPDATE calls SET status = 'settled', cost_nano = ?, input_tokens = ?,"
            " cached_tokens = ?, output_tokens = ? WHERE id = ? AND status = 'reserved'",
            (cost_nano, input_tokens, cached_tokens, output_tokens, call_id),
        )

    def reject(self, call_id: int) -> None:
        """OpenAI refused the request, so nothing was billed."""
        self._finish(
            "UPDATE calls SET status = 'rejected', cost_nano = 0"
            " WHERE id = ? AND status = 'reserved'",
            (call_id,),
        )

    def _finish(self, sql: str, values: tuple[int, ...]) -> None:
        with self._connect() as db:
            if db.execute(sql, values).rowcount != 1:
                raise RuntimeError("This call was already finished or does not exist.")

    def spend(self) -> Spend:
        with self._connect() as db:
            today, total, calls = self._totals(db)
        return Spend(Decimal(today) / NANO, Decimal(total) / NANO, calls)
