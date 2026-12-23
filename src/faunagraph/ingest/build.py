"""Joins the three sources into one animal family tree.

- Catalogue of Life gives the tree and the lists of species.
- Wikidata gives pictures, conservation status and breeds, and links the other two.
- Wikipedia gives the descriptions.

Output: nodes, edges, articles and passages, ready to load into Neo4j and Qdrant, plus a
report of everything that was dropped and why.
"""

import json
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from faunagraph.ingest.files import atomic_path, write_json
from faunagraph.ingest.names import (
    BREED_PARENTS,
    EVERYDAY,
    MAIN_ARTICLES,
    MORE_ARTICLES,
    PET_PARENTS,
    TOGETHER,
)
from faunagraph.ingest.places import clean_places
from faunagraph.ingest.tree import choose_parents, number
from faunagraph.ingest.wikidata import ANIMALS

ROOT = "N"  # Animalia in the Catalogue of Life.
# Both sources use IDs like "Q726" for different animals, so Wikidata's get a prefix.
WD = "wd-"


class InvalidBuildError(RuntimeError):
    """The cleaned data broke a rule, so nothing was published."""


# Every query must return zero.
RULES = {
    "duplicate nodes": "SELECT count(*) - count(DISTINCT id) FROM nodes",
    "nodes without a name": "SELECT count(*) FROM nodes WHERE trim(coalesce(name, '')) = ''",
    "animals outside the tree": "SELECT count(*) FROM nodes"
    " WHERE list_contains(types, 'Animal') AND (enter IS NULL OR (enter > 0 AND parent IS NULL))",
    "animals outside their parent's range": "SELECT count(*) FROM nodes c JOIN nodes p"
    " ON c.parent = p.id WHERE NOT (c.enter > p.enter AND c.leave <= p.leave)",
    "wrong species totals": "SELECT abs((SELECT species + extinct_species FROM nodes"
    " WHERE enter = 0) - (SELECT count(*) FROM nodes WHERE list_contains(types, 'Species')))",
    "living totals that differ from the lists": "SELECT abs((SELECT species FROM nodes"
    " WHERE enter = 0) - (SELECT count(*) FROM nodes WHERE list_contains(types, 'Species')"
    " AND extinct IS NULL))",
    "duplicate edges": "SELECT count(*) - count(DISTINCT (src, rel, dst)) FROM edges",
    "edges to missing nodes": "SELECT count(*) FROM edges WHERE src NOT IN (SELECT id FROM nodes)"
    " OR dst NOT IN (SELECT id FROM nodes)",
    "duplicate passages": "SELECT count(*) - count(DISTINCT passage_id) FROM passages",
    "empty passages": "SELECT count(*) FROM passages WHERE trim(text) = ''",
    "articles without an animal": "SELECT count(*) FROM articles"
    " WHERE animal_id NOT IN (SELECT id FROM nodes)",
    "passages without a source link": "SELECT count(*) FROM passages"
    " WHERE qid NOT IN (SELECT qid FROM articles WHERE url LIKE 'https://en.wikipedia.org/%')",
}


def load_wanted(facts: Path) -> set[str]:
    """The articles worth keeping: every animal, breed and pet."""
    with duckdb.connect() as db:
        rows = db.execute(
            f"SELECT s FROM read_parquet('{(facts / 'parent.parquet').as_posix()}')"  # noqa: S608
            f" UNION SELECT s FROM read_parquet('{(facts / 'breed_kind.parquet').as_posix()}')"
        ).fetchall()
    return {qid for (qid,) in rows} | set(PET_PARENTS) | {ANIMALS}


def build(col: Path, facts: Path, wiki: Path, shards: list[str], out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    limits: dict[str, Any] = {
        "memory_limit": "3GB",
        "threads": 4,
        "preserve_insertion_order": "false",
        "temp_directory": (out / "tmp").as_posix(),
    }
    db = duckdb.connect(config=limits)
    try:
        _load(db, col, facts, wiki, shards)
        _match(db)
        _tree(db)
        _nodes(db)
        _links(db)
        _texts(db)
        report = _report(db, len(shards), col)
        broken = {rule: n for rule, sql in RULES.items() if (n := _one(db, sql))}
        if broken:
            raise InvalidBuildError(f"The build broke these rules: {broken}")
        order = {
            "nodes": "id",
            "edges": "src, rel, dst",
            "articles": "qid",
            "passages": "qid, position",
        }
        for table, columns in order.items():
            with atomic_path(out / f"{table}.parquet") as path:
                db.execute(
                    f"COPY (SELECT * FROM {table} ORDER BY {columns})"  # noqa: S608
                    f" TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
                )
        write_json(out / "report.json", report)
        return report
    finally:
        db.close()


def _one(db: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = db.execute(sql).fetchone()
    return int(row[0]) if row else 0


def _put(db: duckdb.DuckDBPyConnection, name: str, columns: dict[str, list[Any]]) -> None:
    table = pa.table(columns)
    db.register("incoming", table)
    db.execute(f"CREATE TABLE {name} AS SELECT * FROM incoming")  # noqa: S608
    db.unregister("incoming")


def _plain(column: str) -> str:
    """The Catalogue of Life writes "Mus (Mus) musculus" where others write "Mus musculus"."""
    return f"regexp_replace({column}, '^(\\S+) \\([^)]*\\) ', '\\1 ')"


def _stem(column: str) -> str:
    return f"regexp_replace(lower({column}), '(us|a|um|is|e|i|ii)$', '')"


def _load(
    db: duckdb.DuckDBPyConnection, col: Path, facts: Path, wiki: Path, shards: list[str]
) -> None:
    for folder in (col, facts):
        for path in folder.glob("*.parquet"):
            db.execute(
                f"CREATE VIEW {path.stem} AS SELECT * FROM read_parquet('{path.as_posix()}')"  # noqa: S608
            )
    for part in ("articles", "passages"):
        files = [(wiki / f"{shard}.{part}.parquet").as_posix() for shard in shards]
        db.execute(f"CREATE VIEW raw_{part} AS SELECT * FROM read_parquet({files!r})")  # noqa: S608
    db.execute(f"""
        CREATE TABLE accepted AS
        WITH RECURSIVE usable AS (
            SELECT ID AS id, parentID AS parent, {_plain("scientificName")} AS scientific,
                lower(rank) AS rank,
                lower(coalesce(extinct, '')) = 'true' AS extinct
            FROM NameUsage WHERE status IN ('accepted', 'provisionally accepted')
        ), inside AS (
            SELECT * FROM usable WHERE id = '{ROOT}'
            UNION ALL SELECT u.* FROM usable u JOIN inside ON u.parent = inside.id
        ) SELECT * FROM inside;

        CREATE TABLE synonyms AS
        SELECT DISTINCT ID AS old_id, lower({_plain("scientificName")}) AS name, parentID AS id
        FROM NameUsage
        WHERE status IN ('synonym', 'ambiguous synonym') AND parentID IN (SELECT id FROM accepted);

        CREATE TABLE popularity AS
        SELECT s AS qid, max(try_cast(o AS INTEGER)) AS popularity FROM (
            SELECT * FROM taxon_popularity UNION ALL SELECT * FROM breed_popularity
            UNION ALL SELECT * FROM pet_popularity
        ) GROUP BY s;

        CREATE TABLE things AS
        SELECT s AS qid, coalesce(min(trim(o)) FILTER (language = 'en'), min(trim(o))) AS name
        FROM (SELECT *, 'en' AS language FROM thing_label_en
            UNION ALL SELECT *, 'mul' FROM thing_label_mul
            UNION ALL SELECT *, 'en' FROM origin_label_en)
        WHERE trim(o) <> '' GROUP BY s;

        CREATE TABLE wikidata AS
        SELECT s AS qid, min(trim(o)) AS scientific, any_value(rank) AS rank,
            any_value(coalesce(popularity, 0)) AS popularity
        FROM taxon_scientific
        LEFT JOIN (
            SELECT s, min(lower(things.name)) AS rank FROM taxon_rank
            JOIN things ON o = things.qid GROUP BY s
        ) USING (s)
        LEFT JOIN popularity ON popularity.qid = s
        GROUP BY s;

        CREATE TABLE newest AS
        SELECT * FROM raw_articles
        QUALIFY row_number() OVER (PARTITION BY qid ORDER BY revision DESC, title) = 1;
    """)  # noqa: S608


def _match(db: duckdb.DuckDBPyConnection) -> None:
    """Which Wikidata entry is which animal in the Catalogue of Life.

    Tried in order: the ID that Wikidata records, the same name and rank, the same name, an older
    name for the same animal, and the same name with another Latin ending (jacobita, jacobitus).
    A name that fits several animals is not used. Names are shared
    by chance too: Anthophila is both the bees and a genus of moths. So a match by name must also
    be inside the order, class or phylum that Wikidata gives.
    """
    db.execute(f"""
        CREATE TABLE by_name AS
        SELECT lower(scientific) AS name, rank, min(id) AS id, count(*) AS n
        FROM accepted GROUP BY 1, 2;
        CREATE TABLE by_name_only AS
        SELECT name, min(id) AS id, sum(n) AS n FROM by_name GROUP BY 1;
        CREATE TABLE by_old_name AS
        SELECT name, min(id) AS id, count(DISTINCT id) AS n FROM synonyms GROUP BY 1;

        CREATE TABLE by_stem AS
        SELECT {_stem("scientific")} AS stem, min(id) AS id, count(*) AS n FROM accepted
        WHERE rank = 'species' GROUP BY 1;

        CREATE TABLE guesses AS
        SELECT w.qid, w.popularity,
            coalesce(direct.id, same.id, named.id, old.id, stem.id) AS id,
            CASE WHEN direct.id IS NOT NULL THEN 'id' WHEN same.id IS NOT NULL THEN 'name and rank'
                WHEN named.id IS NOT NULL THEN 'name' WHEN old.id IS NOT NULL THEN 'older name'
                WHEN stem.id IS NOT NULL THEN 'other ending'
                END AS how,
            lower(w.scientific) = lower(a.scientific) AS exact
        FROM wikidata w
        LEFT JOIN (
            SELECT s AS qid, coalesce(min(accepted.id), min(synonyms.id)) AS id FROM taxon_col
            LEFT JOIN accepted ON accepted.id = o LEFT JOIN synonyms ON old_id = o GROUP BY s
        ) direct USING (qid)
        LEFT JOIN by_name same
            ON same.name = lower(w.scientific) AND same.rank = w.rank AND same.n = 1
        LEFT JOIN by_name_only named ON named.name = lower(w.scientific) AND named.n = 1
        LEFT JOIN by_old_name old ON old.name = lower(w.scientific) AND old.n = 1
        LEFT JOIN by_stem stem
            ON stem.stem = {_stem("w.scientific")} AND w.rank = 'species' AND stem.n = 1
        LEFT JOIN accepted a ON a.id = coalesce(direct.id, same.id, named.id, old.id, stem.id);
        """)  # noqa: S608
    ranks = ("order", "class", "phylum")
    sure: dict[str, tuple[str, str]] = {
        qid: (animal, rank)
        for qid, animal, rank in db.execute(
            "SELECT qid, g.id, rank FROM guesses g JOIN wikidata USING (qid)"
            " WHERE how IN ('id', 'name and rank') AND list_contains(?, rank)",
            [list(ranks)],
        ).fetchall()
    }
    above = _parents(db)
    parent_of = dict(db.execute("SELECT id, parent FROM accepted").fetchall())
    around: dict[str, frozenset[str]] = {}

    def groups(animal: str) -> frozenset[str]:
        """The large groups around an animal in the Catalogue of Life."""
        if animal not in around:
            parent = parent_of.get(animal)
            higher = groups(parent) if parent and animal != ROOT else frozenset()
            around[animal] = higher | {animal} if animal in large else higher
        return around[animal]

    large = {animal for animal, _ in sure.values()}
    wrong = []
    for qid, animal, latin in db.execute(
        "SELECT qid, id, scientific FROM guesses JOIN wikidata USING (qid)"
        " WHERE id IS NOT NULL AND how <> 'id'"
    ).fetchall():
        # The sources disagree on some orders, such as that of whales. Two-word names are almost
        # never shared by chance, so for them the class is enough.
        level = ranks[1:] if " " in latin else ranks
        step, seen = above.get(qid), {qid}
        while (
            step is not None and not (step in sure and sure[step][1] in level) and step not in seen
        ):
            seen.add(step)
            step = above.get(step)
        if step is not None and step in sure and sure[step][0] not in groups(animal):
            wrong.append(qid)
    _put(db, "wrong", {"qid": wrong or [""]})
    db.execute("""
        CREATE TABLE matches AS SELECT qid, popularity,
            CASE WHEN qid NOT IN (FROM wrong) THEN id END AS id,
            CASE WHEN qid IN (FROM wrong) THEN 'rejected' ELSE how END AS how, exact
        FROM guesses;

        -- Several entries can describe one animal. The best one gives the name and picture.
        CREATE TABLE best AS
        SELECT id, qid, popularity FROM matches WHERE id IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY id ORDER BY
            qid IN (SELECT qid FROM newest) DESC, popularity * if(exact, 3, 1) DESC, qid) = 1;
    """)


def _parents(db: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return dict(
        db.execute(
            "SELECT s, arg_max(o, coalesce(popularity, 0)) FROM parent"
            " LEFT JOIN popularity ON qid = o GROUP BY s"
        ).fetchall()
    )


def _named(db: duckdb.DuckDBPyConnection, names: set[str]) -> dict[str, str]:
    """The best-known animal with each scientific name, preferring the Catalogue of Life."""
    rows = db.execute(
        f"""
        SELECT scientific, id FROM (
            SELECT scientific, id, 1 AS source, coalesce(popularity, 0) AS popularity
            FROM accepted LEFT JOIN best USING (id)
            UNION ALL
            SELECT scientific, coalesce(id, '{WD}' || qid), 2, w.popularity
            FROM wikidata w LEFT JOIN matches USING (qid)
        ) WHERE scientific IN (SELECT unnest(?))
        QUALIFY row_number() OVER (PARTITION BY scientific ORDER BY source, popularity DESC, id) = 1
        """,  # noqa: S608
        [sorted(names)],
    ).fetchall()
    found = dict(rows)
    if missing := names - set(found):
        raise InvalidBuildError(f"No animal has these scientific names: {sorted(missing)}")
    return found


def _tree(db: duckdb.DuckDBPyConnection) -> None:
    """The Catalogue of Life tree, plus animals that only Wikipedia and Wikidata cover."""
    wanted = {*PET_PARENTS.values(), *BREED_PARENTS.values(), *EVERYDAY.values()}
    wanted |= {*MAIN_ARTICLES.values(), *MORE_ARTICLES.values()} - set(TOGETHER)
    wanted |= {latin for _, parts in TOGETHER.values() for latin in parts}
    named = _named(db, {name for name in wanted if not _is_qid(name)})
    known: dict[str, str] = dict(
        db.execute("SELECT qid, id FROM matches WHERE id IS NOT NULL").fetchall()
    )
    links: list[tuple[str, str]] = db.execute(
        f"SELECT id, parent FROM accepted WHERE id <> '{ROOT}'"  # noqa: S608
    ).fetchall()
    above = _parents(db)
    extra: dict[str, str] = {
        qid: named[parent] for qid, parent in PET_PARENTS.items() if qid not in known
    }
    breeds: dict[str, str] = {}
    for qid, kind in db.execute(
        # Breeds with no English or shared name cannot be shown or asked about.
        "SELECT s, o FROM breed_kind WHERE s IN (SELECT s FROM breed_label_en"
        " UNION SELECT s FROM breed_label_mul UNION SELECT qid FROM newest) ORDER BY s, o DESC"
    ).fetchall():
        if kind in BREED_PARENTS and qid not in known:
            parent = BREED_PARENTS[kind]
            breeds[qid] = named[parent] if parent in named else known.get(parent, WD + parent)
    # Animals with an article that the Catalogue of Life does not list, such as many fossils.
    lonely = [
        qid
        for (qid,) in db.execute(
            "SELECT qid FROM newest WHERE qid NOT IN (SELECT qid FROM matches WHERE id IS NOT NULL)"
        ).fetchall()
        if qid in above and qid not in breeds
    ]
    kept = set(lonely) | set(extra)
    for qid in lonely:
        step: str | None = above[qid]
        seen = {qid}
        while step is not None and step not in known and step not in kept and step not in seen:
            seen.add(step)
            step = above.get(step)
        if step is not None and step not in seen:
            extra.setdefault(qid, known.get(step, WD + step))
    colids = {animal for animal, _ in links} | {ROOT}
    own = {WD + qid: parent for qid, parent in {**extra, **breeds}.items()}
    links += own.items()
    # Breeds of an animal that is itself only on Wikidata, such as goats, need that animal too.
    present = colids | set(own)
    for target in {parent for parent in own.values() if parent not in present}:
        step = above.get(target.removeprefix(WD))
        while step is not None and step not in known and WD + step not in present:
            step = above.get(step)
        if step is not None:
            links.append((target, known.get(step, WD + step)))
    together = {(q if q.startswith("group-") else WD + q): v for q, v in TOGETHER.items()}
    for animal, (_, parts) in together.items():
        if animal not in {child for child, _ in links}:
            links.append((animal, parent_of(db, named[parts[0]])))
    chosen = choose_parents(ROOT, links, {})
    del links, above
    # Extinct if either source says so. The totals and the lists must agree.
    gone = {
        animal
        for (animal,) in db.execute(
            "SELECT id FROM accepted WHERE extinct UNION SELECT best.id FROM best"
            " JOIN taxon_status ON s = qid JOIN things ON things.qid = o"
            " WHERE lower(things.name) = 'extinct'"
        ).fetchall()
    }
    every = {
        animal
        for (animal,) in db.execute("SELECT id FROM accepted WHERE rank = 'species'").fetchall()
    }
    living, extinct = every - gone, every & gone
    places = number(ROOT, chosen, living, extinct)
    names = ("parent", "enter", "leave", "depth", "species", "extinct_species")
    columns = list(zip(*places.values(), strict=True))
    _put(
        db,
        "tree",
        {"id": list(places), **{n: list(c) for n, c in zip(names, columns, strict=True)}},
    )
    _put(db, "breeds", {"id": [WD + qid for qid in breeds if WD + qid in places]})
    _put(
        db,
        "together",
        {
            "id": list(together),
            "word": [word for word, _ in together.values()],
            "parts": [[named[latin] for latin in parts] for _, parts in together.values()],
            "ranges": [
                [n for p in parts for n in (places[named[p]].enter, places[named[p]].leave)]
                for _, parts in together.values()
            ],
            "species": [
                sum(places[named[p]].species + (named[p] in living) for p in parts)
                for _, parts in together.values()
            ],
            "extinct_species": [
                sum(places[named[p]].extinct_species for p in parts)
                for _, parts in together.values()
            ],
        },
    )
    _put(
        db,
        "everyday",
        {"id": [named[latin] for latin in EVERYDAY.values()], "name": list(EVERYDAY)},
    )
    pairs = [(t, v, True) for t, v in MAIN_ARTICLES.items()]
    pairs += [(t, v, False) for t, v in MORE_ARTICLES.items()]
    _put(
        db,
        "titled",
        {
            "title": [title for title, _, _ in pairs],
            "id": [v if v in together else named[v] for _, v, _ in pairs],
            "main": [main for _, _, main in pairs],
        },
    )


def parent_of(db: duckdb.DuckDBPyConnection, animal: str) -> str:
    row = db.execute("SELECT parent FROM accepted WHERE id = ?", [animal]).fetchone()
    if row is None:
        raise InvalidBuildError(f"{animal} is not in the Catalogue of Life.")
    return str(row[0])


def _is_qid(name: str) -> bool:
    return name[0] == "Q" and name[1:].isdigit()


def _nodes(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(f"""
        -- Every Wikidata entry in the tree, and the animal it belongs to.
        CREATE TABLE owners AS
        SELECT qid, id FROM matches WHERE id IN (SELECT id FROM tree)
        UNION SELECT id[{len(WD) + 1}:], id FROM tree WHERE starts_with(id, '{WD}')
        UNION SELECT newest.qid, titled.id FROM titled JOIN newest USING (title)
            WHERE newest.qid NOT IN (SELECT qid FROM matches WHERE id IS NOT NULL);

        CREATE TABLE main AS
        SELECT titled.id, newest.qid FROM titled JOIN newest USING (title) WHERE main
        UNION SELECT id, qid FROM best WHERE id IN (SELECT id FROM tree)
            AND id NOT IN (SELECT titled.id FROM titled WHERE main)
        UNION SELECT id, id[{len(WD) + 1}:] FROM tree WHERE starts_with(id, '{WD}');

        CREATE TABLE labels AS
        SELECT s AS qid, coalesce(min(trim(o)) FILTER (n = 1), min(trim(o))) AS label FROM (
            SELECT *, 1 AS n FROM taxon_label_en UNION ALL SELECT *, 1 FROM breed_label_en
            UNION ALL SELECT *, 1 FROM pet_label_en UNION ALL SELECT *, 2 FROM breed_label_mul
        ) WHERE trim(o) <> '' GROUP BY s;

        CREATE TABLE pictures AS
        SELECT s AS qid, min(o) AS picture FROM (
            SELECT * FROM taxon_picture UNION ALL SELECT * FROM breed_picture
            UNION ALL SELECT * FROM pet_picture
        ) GROUP BY s;

        CREATE TABLE statuses AS
        SELECT s AS qid, min(lower(name)) AS status FROM taxon_status
        JOIN things ON o = things.qid GROUP BY s;

        CREATE TABLE aliases AS
        SELECT id, list_sort(list(DISTINCT alias)) AS aliases FROM (
            SELECT taxonID AS id, trim(name) AS alias FROM VernacularName WHERE language = 'eng'
            UNION ALL SELECT id, name FROM everyday
            UNION ALL SELECT id, word FROM together
            UNION ALL SELECT owners.id, trim(o) FROM owners JOIN (
                SELECT * FROM taxon_alias UNION ALL SELECT * FROM taxon_common
                UNION ALL SELECT * FROM taxon_label_en UNION ALL SELECT * FROM breed_alias
                UNION ALL SELECT * FROM breed_label_en UNION ALL SELECT * FROM pet_alias
                UNION ALL SELECT * FROM pet_label_en UNION ALL SELECT * FROM taxon_scientific
            ) ON s = owners.qid
        ) WHERE alias <> '' AND length(alias) <= 80 GROUP BY id;

        CREATE TABLE said AS
        SELECT DISTINCT taxonID AS id, trim(name) AS name, true AS listed FROM VernacularName
        WHERE language = 'eng'
        UNION ALL SELECT DISTINCT owners.id, trim(o), false FROM (
            SELECT * FROM taxon_common UNION ALL SELECT * FROM taxon_alias
            UNION ALL SELECT * FROM taxon_label_en
        ) JOIN owners ON s = owners.qid;

        -- Anyone can edit names, and jokes get in: the silkworm was once "Don Hugo". So a name must
        -- appear in the animal's own article, and the first one there is used. Animals without an
        -- article take a name from the Catalogue of Life only.
        CREATE TABLE common AS
        SELECT id, upper(name[1]) || name[2:] AS common FROM (
            SELECT said.id, coalesce(text[place:place + length(said.name) - 1], said.name) AS name
            FROM said LEFT JOIN main USING (id)
            LEFT JOIN newest ON newest.qid = main.qid
            LEFT JOIN raw_passages p
                ON p.qid = newest.qid AND p.revision = newest.revision AND p.position = 0,
            LATERAL (SELECT instr(lower(text), lower(said.name)) AS place)
            WHERE length(said.name) BETWEEN 3 AND 60
                AND if(newest.qid IS NULL, listed, place > 0)
                AND lower(said.name) NOT IN (
                    SELECT lower(scientific) FROM accepted WHERE accepted.id = said.id
                )
            QUALIFY row_number() OVER (
                PARTITION BY said.id ORDER BY coalesce(place, 0), length(said.name) DESC, said.name
            ) = 1
        );

        CREATE TABLE nodes AS
        SELECT tree.id,
            coalesce(
                CASE WHEN accepted.rank IN ('species', 'subspecies') AND (newest.title IS NULL
                    OR lower(newest.title) IN (lower(accepted.scientific),
                        lower(wikidata.scientific))) THEN common.common END,
                together.word,
                trim(regexp_replace(newest.title, ' \\([^)]*\\)$', '')),
                accepted.scientific, labels.label, wikidata.scientific
            ) AS name,
            coalesce(accepted.scientific, wikidata.scientific) AS scientific,
            coalesce(aliases.aliases, []) AS aliases,
            CASE WHEN accepted.rank = 'species' THEN ['Animal', 'Species']
                WHEN tree.id IN (SELECT id FROM breeds) THEN ['Animal', 'Breed']
                ELSE ['Animal'] END AS types,
            CASE WHEN tree.id IN (SELECT id FROM breeds) THEN 'breed'
                WHEN tree.id IN (SELECT unnest({[WD + qid for qid in PET_PARENTS]!r}))
                    THEN 'domestic animal'
                ELSE coalesce(accepted.rank, wikidata.rank, 'group') END AS rank,
            CASE WHEN accepted.extinct OR status = 'extinct' THEN true END AS extinct,
            status, picture,
            coalesce(popularity.popularity,
                if(tree.id IN (SELECT titled.id FROM titled WHERE main), 200, 0)) AS popularity,
            CASE WHEN newest.qid IS NOT NULL THEN true END AS has_article,
            CASE WHEN accepted.id IS NOT NULL THEN 'Catalogue of Life'
                WHEN together.id IS NOT NULL THEN 'Several groups of the Catalogue of Life'
                ELSE 'Wikidata' END AS source,
            main.qid, tree.parent, enter, leave, depth,
            coalesce(together.species, tree.species) AS species,
            coalesce(together.extinct_species, tree.extinct_species) AS extinct_species,
            coalesce(together.ranges, []) AS ranges
        FROM tree
        LEFT JOIN accepted USING (id)
        LEFT JOIN together USING (id)
        LEFT JOIN main USING (id)
        LEFT JOIN newest ON newest.qid = main.qid
        LEFT JOIN labels ON labels.qid = main.qid
        LEFT JOIN wikidata ON wikidata.qid = main.qid
        LEFT JOIN popularity ON popularity.qid = main.qid
        LEFT JOIN statuses ON statuses.qid = main.qid
        LEFT JOIN pictures ON pictures.qid = main.qid
        LEFT JOIN aliases ON aliases.id = tree.id
        LEFT JOIN common ON common.id = tree.id;
    """)  # noqa: S608


def _links(db: duckdb.DuckDBPyConnection) -> None:
    areas = db.execute("SELECT area FROM Distribution WHERE area <> ''").fetchall()
    pairs = [(a, p) for a, found in clean_places(a for (a,) in areas).items() for p in found]
    _put(db, "clean", {"area": [a for a, _ in pairs], "place": [p for _, p in pairs]})
    db.execute("""
        CREATE TABLE facts AS
        SELECT DISTINCT src, rel, trim(name) AS name FROM (
            SELECT taxonID AS src, 'LIVES_IN' AS rel, place AS name FROM Distribution
            JOIN clean USING (area)
            WHERE coalesce(establishmentMeans, '') NOT IN ('introduced', 'naturalised', 'invasive')
            UNION ALL
            SELECT taxonID, 'EATS', relatedTaxonScientificName FROM SpeciesInteraction
            WHERE type = 'eats'
            UNION ALL
            SELECT owners.id, rel, things.name FROM (
                SELECT s, o, 'LIVES_IN' AS rel FROM rel_LIVES_IN_P183
                UNION ALL SELECT s, o, 'LIVES_IN' FROM rel_LIVES_IN_P9714
                UNION ALL SELECT s, o, 'LIVES_IN' FROM breed_origin
                UNION ALL SELECT s, o, 'HAS_HABITAT' FROM rel_HAS_HABITAT_P2974
                UNION ALL SELECT s, o, 'EATS' FROM rel_EATS_P1034
            ) JOIN owners ON owners.qid = s JOIN things ON things.qid = o
        ) WHERE src IN (SELECT id FROM tree)
            AND length(trim(coalesce(name, ''))) BETWEEN 2 AND 80;

        -- The same place can be written in several ways, so the ID comes from the plain name.
        ALTER TABLE facts ADD COLUMN dst TEXT;
        UPDATE facts SET dst = lower(rel[1:1]) || '-' || md5(lower(name))[1:16];

        INSERT INTO nodes (id, name, aliases, ranges, types)
        SELECT dst, min(name), [], [], [CASE any_value(rel) WHEN 'LIVES_IN' THEN 'Place'
            WHEN 'EATS' THEN 'Food' ELSE 'Habitat' END]
        FROM facts GROUP BY dst;

        CREATE TABLE edges AS
        SELECT id AS src, 'IN_GROUP' AS rel, parent AS dst FROM nodes WHERE parent IS NOT NULL
        UNION ALL SELECT id, 'INCLUDES', unnest(parts) FROM together
        UNION ALL SELECT DISTINCT src, rel, dst FROM facts;
    """)


def _texts(db: duckdb.DuckDBPyConnection) -> None:
    db.execute("""
        CREATE TABLE articles AS
        SELECT newest.*, owners.id AS animal_id FROM newest JOIN owners USING (qid);

        CREATE TABLE passages AS
        SELECT p.qid || '-' || p.position AS passage_id, p.qid, p.position, p.title,
            p.section, p.text
        FROM (
            SELECT DISTINCT ON (qid, revision, position) * FROM raw_passages
        ) p JOIN articles USING (qid, revision)
        QUALIFY row_number() OVER (PARTITION BY p.qid, p.text ORDER BY p.position) = 1;
    """)


def _report(db: duckdb.DuckDBPyConnection, shards: int, col: Path) -> dict[str, Any]:
    def groups(sql: str) -> dict[str, int]:
        return {str(key): int(count) for key, count in db.execute(sql).fetchall()}

    about = col / "about.json"
    return {
        "catalogue_of_life": json.loads(about.read_text("utf-8")) if about.exists() else {},
        "wikipedia_shards": shards,
        "nodes": _one(db, "SELECT count(*) FROM nodes"),
        "animals": _one(db, "SELECT count(*) FROM nodes WHERE list_contains(types, 'Animal')"),
        "living_species": _one(db, "SELECT species FROM nodes WHERE enter = 0"),
        "extinct_species": _one(db, "SELECT extinct_species FROM nodes WHERE enter = 0"),
        "by_rank": groups(
            "SELECT rank, count(*) FROM nodes WHERE rank IS NOT NULL"
            " GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 25"
        ),
        "by_source": groups("SELECT source, count(*) FROM nodes WHERE source <> '' GROUP BY 1"),
        "matched_to_wikidata": groups("SELECT how, count(*) FROM matches GROUP BY 1 ORDER BY 2"),
        "with_a_conservation_status": _one(db, "SELECT count(status) FROM nodes"),
        "with_a_picture": _one(db, "SELECT count(picture) FROM nodes"),
        "edges": _one(db, "SELECT count(*) FROM edges"),
        "edges_by_type": groups("SELECT rel, count(*) FROM edges GROUP BY 1 ORDER BY 2 DESC, 1"),
        "articles": _one(db, "SELECT count(*) FROM articles"),
        "passages": _one(db, "SELECT count(*) FROM passages"),
        "dropped": {
            "articles_not_in_the_tree": _one(
                db, "SELECT count(*) FROM newest WHERE qid NOT IN (SELECT qid FROM articles)"
            ),
            "breeds_of_an_unlisted_kind": _one(
                db,
                "SELECT count(DISTINCT s) FROM breed_kind WHERE s NOT IN (SELECT qid FROM owners)",
            ),
        },
    }
