"""Saving files so that a crash can never leave a half-written one behind."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


@contextmanager
def atomic_path(target: Path) -> Iterator[Path]:
    """Write to a temporary file, then rename it. If `target` exists, it is complete."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    try:
        yield temporary
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(target: Path, value: Any) -> None:
    with atomic_path(target) as path:
        path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
