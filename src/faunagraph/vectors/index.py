"""Embeds passages, best-known articles first, and adds them to Qdrant.

Vectors are also saved in small files. A file is written only after Qdrant has confirmed the
same passages, so a restart repeats at most one group.
"""

import hashlib
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from numpy.typing import NDArray

from faunagraph.ingest.chunk import Passage
from faunagraph.ingest.files import atomic_path
from faunagraph.vectors.embedder import DIMENSIONS, Embedder
from faunagraph.vectors.store import PassageStore

GROUP = 2048
Rows = list[dict[str, Any]]


def embedding_text(row: dict[str, Any]) -> str:
    return Passage(row["animal_id"], row["title"], row["section"], row["text"]).embedding_text


def key_of(row: dict[str, Any]) -> str:
    text = f"{row['passage_id']}\0{embedding_text(row)}"
    return hashlib.blake2b(text.encode(), digest_size=16).hexdigest()


def read_passages(build: Path, work: Path, only: Sequence[str] | None = None) -> Iterator[Rows]:
    """Sorts once into a file, then reads it in small pieces, so memory use stays low."""
    queue = work / f"{build.name}.queue.parquet"
    source = build / "passages.parquet"
    if not queue.exists() or queue.stat().st_mtime < source.stat().st_mtime:
        nodes, articles, passages = (
            f"read_parquet('{(build / name).as_posix()}.parquet')"
            for name in ("nodes", "articles", "passages")
        )
        limits: dict[str, Any] = {
            "memory_limit": "3GB",
            "threads": 3,
            "temp_directory": (work / "tmp").as_posix(),
        }
        with duckdb.connect(config=limits) as db, atomic_path(queue) as path:
            db.execute(
                "COPY (SELECT p.passage_id, n.id AS animal_id, p.title, p.section, p.text,"  # noqa: S608
                " a.url, a.revision, CAST(n.enter AS DOUBLE) AS enter"
                f" FROM {passages} p JOIN {articles} a USING (qid)"
                f" JOIN {nodes} n ON a.animal_id = n.id"
                f" ORDER BY n.popularity DESC, p.qid, p.position) TO '{path.as_posix()}'"
                " (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 20480)"
            )
    if only is not None:
        rows = pq.read_table(queue, filters=pc.field("animal_id").isin(list(only))).to_pylist()
        yield from (rows[i : i + GROUP] for i in range(0, len(rows), GROUP))
        return
    with pq.ParquetFile(queue) as file:
        for batch in file.iter_batches(GROUP):
            yield batch.to_pylist()


def saved_keys(folder: Path) -> set[str]:
    keys: set[str] = set()
    for path in folder.glob("*.parquet"):
        keys.update(pq.read_table(path, columns=["key"]).column("key").to_pylist())
    return keys


def save_group(folder: Path, keys: Sequence[str], vectors: NDArray[np.float32]) -> None:
    flat = pa.array(vectors.astype(np.float16).reshape(-1))
    table = pa.table(
        {"key": list(keys), "vector": pa.FixedSizeListArray.from_arrays(flat, DIMENSIONS)}
    )
    with atomic_path(folder / f"{time.time_ns()}.parquet") as path:
        pq.write_table(table, path)


def refresh_places(
    build: Path, folder: Path, store: PassageStore, log: Callable[[str], None] = print
) -> None:
    """A new build numbers the tree again. Passages keep their vectors and get the new numbers."""
    stamp = folder.parent / "vectors-build.txt"
    source = build / "nodes.parquet"
    current = f"{source.as_posix()} {source.stat().st_mtime_ns}"
    if store.count() == 0 or (stamp.exists() and stamp.read_text(encoding="utf-8") == current):
        stamp.write_text(current, encoding="utf-8")
        return
    done = saved_keys(folder)
    places: dict[tuple[str, float], list[str]] = {}
    for rows in read_passages(build, folder.parent):
        for row in rows:
            if key_of(row) in done:
                places.setdefault((row["animal_id"], row["enter"]), []).append(row["passage_id"])
    store.move([(passages, *place) for place, passages in places.items()])
    stamp.write_text(current, encoding="utf-8")
    log(f"{len(places):,} animals have their new place in the tree")


def index_passages(
    build: Path,
    folder: Path,
    store: PassageStore,
    embedder: Embedder,
    limit: int | None = None,
    only: Sequence[str] | None = None,
    log: Callable[[str], None] = print,
) -> int:
    """Index up to `limit` passages, or `only` some animals. Returns how many were newly added."""
    folder.mkdir(parents=True, exist_ok=True)
    refresh_places(build, folder, store, log)
    done = saved_keys(folder)
    log(f"{len(done):,} passages already indexed")
    seen = added = 0
    start = time.perf_counter()
    for rows in read_passages(build, folder.parent, only):
        if limit is not None and seen >= limit:
            break
        rows = rows[: limit - seen] if limit is not None else rows
        seen += len(rows)
        fresh = [(key, row) for row in rows if (key := key_of(row)) not in done]
        if not fresh:
            continue
        chosen = [row for _, row in fresh]
        vectors = embedder.embed([embedding_text(row) for row in chosen])
        store.add(chosen, vectors)
        save_group(folder, [key for key, _ in fresh], vectors)
        added += len(fresh)
        rate = added / (time.perf_counter() - start)
        log(f"{seen:,} done, {rate:.0f}/s, now at: {chosen[-1]['title']}")
    return added
