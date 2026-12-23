"""Loads a cleaned build into Neo4j."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
from neo4j import Driver

from faunagraph.graph.relations import THINGS

BATCH = 20_000
NODE_TYPES = {"Animal", "Species", "Breed", *THINGS.values()}
RELATIONS = {"IN_GROUP", "INCLUDES", *THINGS}

SCHEMA = [
    "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE",
    "CREATE FULLTEXT INDEX animal_names IF NOT EXISTS FOR (n:Animal)"
    " ON EACH [n.name, n.scientific, n.aliases]"
    " OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}}",
    # Everything inside a group is one range of `enter`, so these answer "all species of X".
    "CREATE INDEX animal_enter IF NOT EXISTS FOR (n:Animal) ON (n.enter)",
    "CREATE INDEX animal_rank IF NOT EXISTS FOR (n:Animal) ON (n.rank, n.enter)",
    "CREATE INDEX species_enter IF NOT EXISTS FOR (n:Species) ON (n.enter)",
    "CREATE INDEX species_fame IF NOT EXISTS FOR (n:Species) ON (n.popularity)",
    "CREATE INDEX species_status IF NOT EXISTS FOR (n:Species) ON (n.status)",
    "CREATE INDEX breed_enter IF NOT EXISTS FOR (n:Breed) ON (n.enter)",
    "CREATE INDEX place_key IF NOT EXISTS FOR (n:Place) ON (n.key)",
]


def _batches(db: duckdb.DuckDBPyConnection, sql: str) -> Iterator[list[dict[str, Any]]]:
    cursor = db.execute(sql)
    names = [column[0] for column in cursor.description or []]
    while rows := cursor.fetchmany(BATCH):
        # Missing values are left out, which keeps two million small nodes small.
        yield [
            {key: value for key, value in zip(names, row, strict=True) if value not in (None, [])}
            for row in rows
        ]


def loaded_build(driver: Driver) -> str | None:
    """The build that is fully loaded. None if there is none, or if a load was interrupted."""
    with driver.session() as session:
        record = session.run("MATCH (b:Build) RETURN b.name AS name").single()
        return str(record["name"]) if record else None


def load_graph(driver: Driver, build: Path, log: Callable[[str], None] = print) -> dict[str, int]:
    """Replace the whole graph. A marker is written last, so an unfinished load is detectable."""
    nodes, edges = ((build / f"{part}.parquet").as_posix() for part in ("nodes", "edges"))
    with driver.session() as session:
        log("Clearing the old graph")
        session.run("MATCH (b:Build) DELETE b").consume()
        # Links go first: a node with thousands of links is too much to delete in one step.
        for statement in (
            "MATCH ()-[r]->() CALL (r) { DELETE r } IN TRANSACTIONS OF 20000 ROWS",
            "MATCH (n) CALL (n) { DELETE n } IN TRANSACTIONS OF 20000 ROWS",
        ):
            session.run(statement).consume()
        for statement in SCHEMA:
            session.run(statement).consume()
        with duckdb.connect() as db:
            groups = db.execute(
                f"SELECT DISTINCT types FROM read_parquet('{nodes}') ORDER BY 1"  # noqa: S608
            ).fetchall()
            total = 0
            for (types,) in groups:
                if not set(types) <= NODE_TYPES:
                    raise ValueError(f"Unknown node types: {types}")
                literal = "[" + ", ".join(f"'{name}'" for name in types) + "]"
                key = ", lower(name) AS key" if "Animal" not in types else ""
                sql = f"SELECT * EXCLUDE (types){key} FROM read_parquet('{nodes}') WHERE types = {literal}"  # noqa: E501, S608
                for rows in _batches(db, sql):
                    session.run(
                        f"UNWIND $rows AS row CREATE (n:Entity:{':'.join(types)}) SET n = row",
                        rows=rows,
                    ).consume()
                    total += len(rows)
                    if total % 200_000 < BATCH:
                        log(f"{total:,} nodes so far")
            log(f"{total:,} nodes")
            session.run("CALL db.awaitIndexes(900)").consume()
            links = 0
            for relation in sorted(RELATIONS):
                sql = f"SELECT src, dst FROM read_parquet('{edges}') WHERE rel = '{relation}'"  # noqa: S608
                for rows in _batches(db, sql):
                    session.run(
                        "UNWIND $rows AS row MATCH (a:Entity {id: row.src})"
                        " MATCH (b:Entity {id: row.dst})"
                        f" CREATE (a)-[:{relation}]->(b)",
                        rows=rows,
                    ).consume()
                    links += len(rows)
                log(f"{relation}: {links:,} links so far")
        record = session.run(
            "MATCH (n:Entity) WITH count(n) AS nodes"
            " MATCH ()-[r]->() RETURN nodes, count(r) AS edges"
        ).single(strict=True)
        stored = {"nodes": int(record["nodes"]), "edges": int(record["edges"])}
        if stored != {"nodes": total, "edges": links}:
            raise RuntimeError(f"Loaded {total} nodes and {links} edges but found {stored}.")
        session.run("CREATE (:Build {name: $name})", name=build.name).consume()
    return stored
