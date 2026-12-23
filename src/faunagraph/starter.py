"""A small slice of the real data that ships with the repository.

It lets someone try FaunaGraph in minutes, without the full download or the long embedding run.
Some whole groups are kept complete, so "types of ants" still lists every ant.
"""

from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from faunagraph.ingest.build import ROOT
from faunagraph.ingest.files import atomic_path
from faunagraph.ingest.tree import number

FOLDER = Path("sample")
COMPLETE = ["Formicidae", "Felidae", "Canidae", "Cetacea", "Pholidota", "Spheniscidae", "Ursidae"]


# The animals in the example questions, whatever their popularity.
EXAMPLES = [
    "Paraponera clavata", "Somniosus microcephalus", "Lithobates sylvaticus", "Pholidota",
    "Hippopotamus amphibius", "Cetacea", "Formicidae", "Formica rufa", "Lasius niger",
    "Anoplolepis gracilipes", "Dermochelys coriacea", "Ambystoma mexicanum",
]  # fmt: skip
PASSAGES = 20  # The first passages of each article are enough to try the app.


def make_starter(build: Path, out: Path, known: int, articles: int) -> dict[str, int]:
    """Complete groups, the `known` best-known animals, and the best-known `articles`."""
    out.mkdir(parents=True, exist_ok=True)
    limits: dict[str, Any] = {
        "memory_limit": "2GB",
        "threads": 3,
        "preserve_insertion_order": False,
    }
    counts = {}
    with duckdb.connect(config=limits) as db:
        for name in ("nodes", "edges", "articles", "passages"):
            source = (build / f"{name}.parquet").as_posix()
            db.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{source}')")  # noqa: S608
        db.execute(
            """
            CREATE TABLE picked AS
            SELECT DISTINCT a.id, a.enter FROM nodes a JOIN nodes g
                ON a.enter BETWEEN g.enter AND g.leave WHERE list_contains(?, g.scientific)
            UNION SELECT id, enter FROM nodes WHERE list_contains(?, scientific)
                AND enter IS NOT NULL
            UNION (SELECT id, enter FROM nodes WHERE enter IS NOT NULL
                ORDER BY popularity DESC, id LIMIT ?)
            """,
            [COMPLETE, EXAMPLES, known],
        )
        # Every group above a chosen animal is needed to connect it to the root.
        db.execute("""
            CREATE TABLE chosen AS
            WITH RECURSIVE up AS (
                SELECT id FROM picked
                UNION SELECT dst FROM edges JOIN picked ON src = picked.id WHERE rel = 'INCLUDES'
                UNION SELECT n.parent FROM up JOIN nodes n USING (id) WHERE n.parent IS NOT NULL
            ) SELECT id FROM up
        """)
        rows = db.execute(
            "SELECT id, parent, list_contains(types, 'Species'), extinct IS NOT NULL"
            " FROM nodes WHERE id IN (FROM chosen)"
        ).fetchall()
        # Numbers and totals are worked out again, so the sample never claims more than it holds.
        places = number(
            ROOT,
            {animal: parent for animal, parent, _, _ in rows if parent},
            {animal for animal, _, species, extinct in rows if species and not extinct},
            {animal for animal, _, species, extinct in rows if species and extinct},
        )
        names = ("parent", "enter", "leave", "depth", "species", "extinct_species")
        columns = zip(names, zip(*places.values(), strict=True), strict=True)
        db.register("numbered", pa.table({"id": list(places), **{n: list(c) for n, c in columns}}))
        # Everyday groups such as fish add up their parts, which are numbered again too.
        db.execute("""
            CREATE TABLE fresh AS
            SELECT f.* REPLACE (
                coalesce(t.species, f.species) AS species,
                coalesce(t.extinct_species, f.extinct_species) AS extinct_species
            ), coalesce(t.ranges, []) AS ranges
            FROM numbered f LEFT JOIN (
                SELECT src AS id, CAST(sum(p.species) AS BIGINT) AS species,
                    CAST(sum(p.extinct_species) AS BIGINT) AS extinct_species,
                    flatten(list([p.enter, p.leave] ORDER BY p.enter)) AS ranges
                FROM edges JOIN numbered p ON dst = p.id WHERE rel = 'INCLUDES' GROUP BY src
            ) t USING (id)
        """)
        selects = {
            "edges": "SELECT * FROM edges WHERE src IN (FROM chosen)",
            "nodes": "SELECT n.* REPLACE (f.enter AS enter, f.leave AS leave, f.depth AS depth,"
            " f.species AS species, f.extinct_species AS extinct_species, f.ranges AS ranges)"
            " FROM nodes n JOIN fresh f USING (id)"
            " UNION ALL SELECT * FROM nodes WHERE enter IS NULL"
            " AND id IN (SELECT dst FROM s_edges)",
            "articles": f"SELECT a.* FROM articles a JOIN nodes n ON a.animal_id = n.id"  # noqa: S608
            f" WHERE a.animal_id IN (FROM chosen)"
            f" ORDER BY n.scientific IN {tuple(EXAMPLES)} DESC, n.popularity DESC, a.qid"
            f" LIMIT {int(articles)}",
            "passages": "SELECT * FROM passages WHERE qid IN (SELECT qid FROM s_articles)"  # noqa: S608
            f" AND position < {PASSAGES}",
        }
        for name, sql in selects.items():
            db.execute(f"CREATE TABLE s_{name} AS {sql}")
            with atomic_path(out / f"{name}.parquet") as path:
                db.execute(
                    f"COPY (SELECT * FROM s_{name} ORDER BY ALL)"  # noqa: S608
                    f" TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
                )
            counts[name] = db.execute(f"SELECT count(*) FROM s_{name}").fetchall()[0][0]  # noqa: S608
    return counts
