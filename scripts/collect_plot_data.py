"""Collects the numbers behind the README plots into docs/plots/, so anyone can redraw them.

Needs the full build and both databases: `uv run --group plots python scripts/collect_plot_data.py`
"""

import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
from qdrant_client import QdrantClient
from sklearn.manifold import TSNE

from faunagraph.config import Settings
from faunagraph.ingest.files import write_json
from faunagraph.service import Service
from faunagraph.vectors.store import PASSAGES, point_id

BUILD = Path("data/build/full")
OUT = Path("docs/plots")
# The groups people know, with the scientific name that finds each in the tree.
GROUPS = {
    "Beetles": "Coleoptera", "Flies": "Diptera", "Butterflies and moths": "Lepidoptera",
    "Ants, bees and wasps": "Hymenoptera", "True bugs": "Hemiptera", "Other insects": "Insecta",
    "Spiders and relatives": "Arachnida", "Snails and other molluscs": "Mollusca",
    "Crabs and other crustaceans": "Crustacea", "Fish": "Pisces", "Worms": "Annelida",
    "Reptiles": "Reptilia", "Birds": "Aves", "Amphibians": "Amphibia", "Mammals": "Mammalia",
}  # fmt: skip
CLASSES = ["Mammals", "Birds", "Reptiles", "Amphibians", "Fish", "Ants, bees and wasps",
           "Butterflies and moths", "Beetles", "Spiders and relatives",
           "Snails and other molluscs"]  # fmt: skip
STATUSES = ["least concern", "near threatened", "vulnerable", "endangered",
            "critically endangered", "extinct in the wild"]  # fmt: skip
MAPPED = ["Birds", "Mammals", "Fish", "Reptiles", "Ants, bees and wasps", "Beetles",
          "Butterflies and moths", "Spiders and relatives"]  # fmt: skip


def tree(db: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    spans: dict[str, list[tuple[int, int]]] = {}
    totals = {}
    for name, latin in GROUPS.items():
        row = db.execute(
            "SELECT enter, leave, ranges, species FROM nodes WHERE scientific = ?"
            " AND enter IS NOT NULL ORDER BY popularity DESC LIMIT 1",
            [latin],
        ).fetchone()
        if row is None:
            raise RuntimeError(f"{latin} is not in the tree.")
        enter, leave, ranges, species = row
        spans[name] = list(zip(ranges[::2], ranges[1::2], strict=True)) or [(enter, leave)]
        totals[name] = species
    everything = db.execute("SELECT species FROM nodes WHERE enter = 0").fetchall()[0][0]
    totals["Other insects"] -= sum(totals[g] for g in list(GROUPS)[:5])
    totals["Everything else"] = everything - sum(totals.values())

    def inside(name: str) -> str:
        return " OR ".join(f"n.enter BETWEEN {a} AND {b}" for a, b in spans[name])

    status, known = {}, {}
    for name in CLASSES:
        rows = db.execute(
            f"SELECT status, count(*) FROM nodes n WHERE ({inside(name)})"  # noqa: S608
            " AND list_contains(types, 'Species') AND extinct IS NULL GROUP BY 1"
        ).fetchall()
        found = dict(rows)
        status[name] = {s: found.get(s, 0) for s in [*STATUSES, "data deficient"]}
        row = db.execute(
            f"SELECT count(*), count(has_article), count(picture), count(status),"  # noqa: S608
            " count(*) FILTER (id IN (SELECT src FROM edges WHERE rel = 'LIVES_IN'))"
            f" FROM nodes n WHERE ({inside(name)}) AND list_contains(types, 'Species')"
            " AND extinct IS NULL"
        ).fetchall()[0]
        known[name] = {
            "species": row[0],
            "Article": row[1] / row[0],
            "Photo": row[2] / row[0],
            "Status": row[3] / row[0],
            "Places": row[4] / row[0],
        }
    ants = db.execute(
        "SELECT c.name, c.species FROM nodes c JOIN nodes p ON c.parent = p.id"
        " WHERE p.scientific = 'Formicidae' AND c.species > 0 ORDER BY 2 DESC"
    ).fetchall()
    return {"species": totals, "status": status, "known": known, "ants": ants, "spans": spans}


def places(db: duckdb.DuckDBPyConnection) -> list[tuple[str, int]]:
    countries = json.loads(
        Path("src/faunagraph/ingest/countries.json").read_text(encoding="utf-8")
    ).values()
    return db.execute(
        "SELECT p.name, count(DISTINCT e.src) FROM edges e JOIN nodes p ON p.id = e.dst"
        " JOIN nodes a ON a.id = e.src WHERE e.rel = 'LIVES_IN' AND list_contains(?, p.name)"
        " AND list_contains(a.types, 'Species') AND a.extinct IS NULL"
        " GROUP BY 1 ORDER BY 2 DESC LIMIT 20",
        [list(countries)],
    ).fetchall()


def lengths(db: duckdb.DuckDBPyConnection) -> list[tuple[int, int]]:
    """How many articles have how many passages."""
    return db.execute(
        "SELECT least(n, 20) AS size, count(*) FROM"
        " (SELECT qid, count(*) AS n FROM passages GROUP BY qid) GROUP BY 1 ORDER BY 1"
    ).fetchall()


def answers() -> dict[str, Any]:
    questions = {
        q["id"]: q for q in json.loads(Path("eval/questions.json").read_text(encoding="utf-8"))
    }
    rows = json.loads(Path("eval/answers.json").read_text(encoding="utf-8"))
    result: dict[str, Any] = {"outcome": {}, "category": {}, "fame": {}, "seconds": {}, "size": {}}
    size = Counter(q["category"] for q in questions.values())
    result["size"] = dict(size)
    for setup in ("memory", "vector", "hybrid", "agent"):
        mine = [r for r in rows if r["setup"] == setup]
        right = sum(r["right"] for r in mine)
        wrong = sum(r["answered"] and not r["right"] for r in mine)
        result["outcome"][setup] = {
            "right": right, "none": len(mine) - right - wrong, "wrong": wrong,
        }  # fmt: skip
        by: dict[str, list[bool]] = defaultdict(list)
        fame: dict[str, list[bool]] = defaultdict(list)
        for r in mine:
            by[questions[r["id"]]["category"]].append(r["right"])
            fame[questions[r["id"]]["fame"]].append(r["right"])
        result["category"][setup] = {k: statistics.mean(v) for k, v in by.items()}
        result["fame"][setup] = {k: statistics.mean(v) for k, v in fame.items() if k}
        result["seconds"][setup] = sorted(r["seconds"] for r in mine)
    return result


def ranks(service: Service) -> dict[str, list[float]]:
    """How often the right animal is among the first k, for k from 1 to 10."""
    questions = json.loads(Path("eval/questions.json").read_text(encoding="utf-8"))
    wanted = [q for q in questions if q["category"] == "description to animal"]
    found: dict[str, list[int]] = defaultdict(list)
    for q in wanted:
        text, store = q["question"], service.passages
        both = store.search(text, 60)
        scores = service.reranker.score(text, [f"{h.title}\n{h.text}" for h in both])
        results = {
            "Vectors only": store.search(text, 60, using=("dense",)),
            "Keywords only": store.search(text, 60, using=("bm25",)),
            "Both": both,
            "Both, then reranked": [both[i] for i in np.argsort(scores)[::-1]],
        }
        for name, hits in results.items():
            animals = list(dict.fromkeys(h.animal_id for h in hits))
            found[name].append(animals.index(q["target"]) + 1 if q["target"] in animals else 99)
    return {
        name: [sum(r <= k for r in places) / len(places) for k in range(1, 11)]
        for name, places in found.items()
    }


def steps() -> list[dict[str, Any]]:
    """Where the time of each recorded demo answer went, in milliseconds."""
    recorded = json.loads(Path("web/public/recordings.json").read_text(encoding="utf-8"))
    rows = []
    for item in recorded["questions"]:
        spent: Counter[str] = Counter()
        tools = []
        for event in item["events"]:
            if event["type"] != "step":
                continue
            if event["node"] == "tool":
                tools.append(event["ms"])  # Tools run side by side, so only the slowest counts.
            else:
                spent[event["node"]] += event["ms"]
        spent["tool"] = max(tools, default=0)
        rows.append({"question": item["question"], **spent})
    return rows


def vector_map(db: duckdb.DuckDBPyConnection, spans: dict[str, list[tuple[int, int]]]) -> None:
    """Every indexed animal placed by the meaning of its first paragraph, flattened to 2D."""
    rows = db.execute(
        "SELECT a.qid || '-0', n.enter, n.name FROM articles a JOIN nodes n ON a.animal_id = n.id"
        " ORDER BY n.popularity DESC, a.qid LIMIT 7000"
    ).fetchall()
    client = QdrantClient(url=Settings().qdrant_url, timeout=60)
    vectors, kept = [], []
    for start in range(0, len(rows), 500):
        part = {point_id(p): (enter, name) for p, enter, name in rows[start : start + 500]}
        for point in client.retrieve(PASSAGES, list(part), with_vectors=["dense"]):
            vectors.append(point.vector["dense"])  # type: ignore[index, call-overload]
            kept.append(part[str(point.id)])
    flat = TSNE(perplexity=35, metric="cosine", init="pca", random_state=7).fit_transform(
        np.array(vectors, dtype=np.float32)
    )
    with (OUT / "map.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["x", "y", "group", "name"])
        for (x, y), (enter, name) in zip(flat, kept, strict=True):
            group = next((g for g in MAPPED if any(a <= enter <= b for a, b in spans[g])), "Other")
            writer.writerow([f"{x:.2f}", f"{y:.2f}", group, name])
    print(f"{len(kept):,} animals on the map")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    limits: dict[str, Any] = {"memory_limit": "2GB", "threads": 3}
    with duckdb.connect(config=limits) as db:
        for name in ("nodes", "edges", "articles", "passages"):
            path = (BUILD / f"{name}.parquet").as_posix()
            db.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path}')")  # noqa: S608
        found = tree(db)
        spans = found.pop("spans")
        service = Service(Settings())
        report = json.loads((BUILD / "report.json").read_text(encoding="utf-8"))
        data = {
            **found,
            "places": places(db),
            "lengths": lengths(db),
            "matched": report["matched_to_wikidata"],
            "totals": {k: report[k] for k in ("animals", "living_species", "extinct_species",
                                              "edges", "articles", "passages")},
            "answers": answers(),
            "ranks": ranks(service),
            "steps": steps(),
            "indexed": service.passages.count(),
        }  # fmt: skip
        service.close()
        write_json(OUT / "data.json", data)
        vector_map(db, spans)


if __name__ == "__main__":
    main()
