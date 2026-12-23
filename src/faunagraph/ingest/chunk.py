"""Splits a structured Wikipedia article into passages that keep their section name."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

MAX_CHARS = 1000  # About 200 to 250 tokens, well inside the embedder's 512-token window.
MIN_CHARS = 60  # Shorter leftovers carry no searchable meaning.
SKIPPED = {"references", "external links", "see also", "further reading", "notes", "bibliography"}


@dataclass(frozen=True)
class Passage:
    qid: str
    title: str
    section: str
    text: str

    @property
    def embedding_text(self) -> str:
        """The title and section give a passage like 'He directed it' its missing context."""
        return f"{self.title} | {self.section}\n{self.text}"


def split_article(qid: str, title: str, sections: list[dict[str, Any]]) -> list[Passage]:
    passages: list[Passage] = []
    for name, blocks in _sections(sections, ""):
        for text in _pack(blocks):
            if len(text) >= MIN_CHARS:
                passages.append(Passage(qid, title, name, text))
    return passages


def _sections(parts: list[dict[str, Any]], parent: str) -> Iterator[tuple[str, list[str]]]:
    for part in parts:
        name = (part.get("name") or "").strip()
        if part.get("type") != "section" or name.lower() in SKIPPED:
            continue
        path = f"{parent} > {name}" if parent and name else name or parent
        children = part.get("has_parts") or []
        blocks = [text for child in children if (text := _text(child))]
        if blocks:
            yield path, blocks
        yield from _sections(children, path)


def _text(part: dict[str, Any]) -> str:
    """The text of a paragraph or list. Nested sections are handled separately."""
    if part.get("type") == "section":
        return ""
    own = (part.get("value") or "").strip()
    items = [text for child in part.get("has_parts") or [] if (text := _text(child))]
    return " ".join(([own] if own else []) + (["; ".join(items)] if items else []))


def _pack(blocks: list[str]) -> Iterator[str]:
    """Join short blocks and split long ones, breaking at sentence ends where possible."""
    current = ""
    for piece in (piece for block in blocks for piece in _pieces(block)):
        if current and len(current) + 1 + len(piece) > MAX_CHARS:
            yield current
            current = ""
        current = f"{current} {piece}".strip()
    if current:
        yield current


def _pieces(block: str) -> Iterator[str]:
    for sentence in re.split(r"(?<=[.!?;])\s+", block):
        for start in range(0, len(sentence), MAX_CHARS):
            yield sentence[start : start + MAX_CHARS]
