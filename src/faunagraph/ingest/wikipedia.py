"""Downloads the Wikipedia articles (CC BY-SA 4.0) that belong to our animals.

The dataset is split into shards. A shard's article list is written last, so a shard with an
article list is complete. Only the needed columns are read, never the whole 34.6 GiB.
"""

import json
import os
import re
import time
from collections.abc import Callable, Container, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from faunagraph.ingest.chunk import split_article
from faunagraph.ingest.files import atomic_path, write_json

# Set before the import that reads it. The default of 10 seconds is too short on a slow line.
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "90")
from huggingface_hub import HfApi, HfFileSystem

DATASET = "wikimedia/structured-wikipedia"
COLUMNS = ["name", "url", "main_entity", "sections", "version.identifier"]
ARTICLES = pa.schema(
    [
        ("qid", pa.string()),
        ("title", pa.string()),
        ("url", pa.string()),
        ("revision", pa.int64()),
    ]
)
PASSAGES = pa.schema(
    [
        ("qid", pa.string()),
        ("revision", pa.int64()),
        ("position", pa.int32()),
        ("title", pa.string()),
        ("section", pa.string()),
        ("text", pa.string()),
    ]
)
Rows = list[dict[str, Any]]


def convert(row: dict[str, Any], wanted: Container[str]) -> tuple[Rows, Rows]:
    qid = (row["main_entity"] or {}).get("identifier")
    if not qid or qid not in wanted or not row["sections"]:
        return [], []
    revision = row["version"]["identifier"]
    article = {
        "qid": qid,
        "title": row["name"],
        "url": row["url"],
        "revision": revision,
    }
    split = split_article(qid, row["name"], json.loads(row["sections"]))
    passages = [
        {**vars(passage), "revision": revision, "position": position}
        for position, passage in enumerate(split)
    ]
    return [article], passages


def read_shard(path: str, wanted: Container[str], workers: int = 6) -> tuple[Rows, Rows]:
    filesystem = HfFileSystem()

    def read_group(group: int) -> tuple[Rows, Rows]:
        with filesystem.open(path) as handle:
            rows = pq.ParquetFile(handle).read_row_group(group, columns=COLUMNS).to_pylist()
        found = [convert(row, wanted) for row in rows]
        return [a for item in found for a in item[0]], [p for item in found for p in item[1]]

    with filesystem.open(path) as handle:
        groups = pq.ParquetFile(handle).num_row_groups
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(read_group, range(groups)))
    return [a for r in results for a in r[0]], [p for r in results for p in r[1]]


def save_shard(folder: Path, name: str, articles: Rows, passages: Rows) -> None:
    with atomic_path(folder / f"{name}.passages.parquet") as path:
        pq.write_table(pa.Table.from_pylist(passages, schema=PASSAGES), path)
    with atomic_path(folder / f"{name}.articles.parquet") as path:
        pq.write_table(pa.Table.from_pylist(articles, schema=ARTICLES), path)


def list_shards(folder: Path) -> list[str]:
    """Pin the dataset version on the first run, so a resumed build never mixes versions."""
    manifest = folder / "manifest.json"
    if not manifest.exists():
        revision = HfApi().dataset_info(DATASET).sha
        found = HfFileSystem().glob(f"datasets/{DATASET}@{revision}/enwiki/data/*.parquet")
        shards = sorted((str(p) for p in found), key=lambda p: int(p.rsplit("_", 1)[1][:-8]))
        if not shards:
            raise RuntimeError("No Wikipedia files were found.")
        write_json(manifest, {"dataset": DATASET, "revision": revision, "shards": shards})
    shards_saved: list[str] = json.loads(manifest.read_text(encoding="utf-8"))["shards"]
    return shards_saved


def _patiently(
    work: Callable[[], tuple[Rows, Rows]],
    log: Callable[[str], None],
    sleep: Callable[[float], None],
    attempts: int = 60,
) -> tuple[Rows, Rows]:
    """Outages of the file server can last hours, so wait and repeat instead of giving up."""
    for attempt in range(1, attempts):
        try:
            return work()
        except (OSError, httpx.HTTPError) as error:
            wait = min(30 * attempt, 300)
            log(f"The file server failed ({type(error).__name__}). Trying again in {wait}s.")
            sleep(wait)
    return work()


def download_articles(
    folder: Path,
    wanted: Container[str],
    limit: int | None = None,
    log: Callable[[str], None] = print,
    read: Callable[[str, Container[str]], tuple[Rows, Rows]] = read_shard,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Process shards in order, or only the first `limit`. Returns the shards to use."""
    shards = list_shards(folder)
    used: list[str] = []
    total = 0
    for number, path in enumerate(shards[:limit], 1):
        name = Path(path).stem
        done = folder / f"{name}.articles.parquet"
        resumed = done.exists()
        if not resumed:
            save_shard(folder, name, *_patiently(partial(read, path, wanted), log, sleep))
        total += pq.read_metadata(done).num_rows
        used.append(name)
        state = "already saved" if resumed else "saved"
        log(f"Part {number}/{len(shards)} {state}: {total:,} animal articles so far")
    return used


EVERYDAY = "everyday"  # The name of the extra shard.
API = "https://en.wikipedia.org/w/api.php"


def sections_of(text: str) -> list[dict[str, Any]]:
    """Plain article text with "== Diet ==" headings, in the shape of the main dataset."""
    found: list[dict[str, Any]] = [{"type": "section", "name": "Abstract", "has_parts": []}]
    for line in text.splitlines():
        if heading := re.fullmatch(r"(=+)\s*(.*?)\s*\1", line.strip()):
            found.append({"type": "section", "name": heading[2], "has_parts": []})
        elif line.strip():
            found[-1]["has_parts"].append({"type": "paragraph", "value": line.strip()})
    return found


def _page(
    client: httpx.Client, title: str, log: Callable[[str], None], sleep: Callable[[float], None]
) -> dict[str, Any]:
    params = {
        "action": "query", "format": "json", "formatversion": "2", "titles": title,
        "prop": "extracts|revisions|pageprops|info", "explaintext": "1", "rvprop": "ids",
        "inprop": "url", "ppprop": "wikibase_item",
    }  # fmt: skip
    for _ in range(10):
        try:
            reply = client.get(API, params=params)
        except httpx.TransportError as error:
            log(f"{title}: {type(error).__name__}. Trying again.")
            sleep(10)
            continue
        if reply.status_code != 429:
            reply.raise_for_status()
            page: dict[str, Any] = reply.json()["query"]["pages"][0]
            return page
        asked = reply.headers.get("Retry-After", "")
        wait = min(int(asked), 600) + 1 if asked.isdigit() else 60
        log(f"Wikipedia asked us to wait {wait}s")
        sleep(wait)
    raise RuntimeError("Wikipedia is not answering. Run this again later to continue.")


def download_everyday(
    folder: Path,
    titles: Iterable[str],
    client: httpx.Client | None = None,
    log: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Articles about everyday words such as "Snake", one by one from Wikipedia itself."""
    if (folder / f"{EVERYDAY}.articles.parquet").exists():
        return EVERYDAY
    articles: Rows = []
    passages: Rows = []
    client = client or httpx.Client(
        timeout=60, headers={"User-Agent": "faunagraph/0.1 (portfolio dataset build)"}
    )
    wanted = list(titles)
    for title in wanted:
        # Each article is kept as it arrives, so a restart does not ask for it again.
        saved = folder / "everyday" / f"{re.sub(r'[^A-Za-z]+', '-', title)}.json"
        if not saved.exists():
            sleep(1)  # One polite request at a time.
            write_json(saved, _page(client, title, log, sleep))
        page = json.loads(saved.read_text(encoding="utf-8"))
        if "missing" in page or not page.get("extract"):
            raise RuntimeError(f"Wikipedia has no article called {title}.")
        qid, revision = page["pageprops"]["wikibase_item"], page["revisions"][0]["revid"]
        articles.append({"qid": qid, "title": title, "url": page["fullurl"], "revision": revision})
        split = split_article(qid, title, sections_of(page["extract"]))
        passages += [
            {**vars(passage), "revision": revision, "position": position}
            for position, passage in enumerate(split)
        ]
    save_shard(folder, EVERYDAY, articles, passages)
    log(f"{len(articles)} articles about everyday words saved")
    return EVERYDAY
