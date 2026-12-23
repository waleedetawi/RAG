from pathlib import Path

import duckdb
import pytest

from faunagraph.graph.load import NODE_TYPES, RELATIONS
from faunagraph.starter import FOLDER, make_starter


@pytest.mark.skipif(not (FOLDER / "nodes.parquet").exists(), reason="The sample is not built yet.")
def test_the_bundled_sample_is_complete_and_can_be_rebuilt_from_itself(tmp_path: Path) -> None:
    counts = make_starter(FOLDER, tmp_path, known=10**7, articles=10**7)
    with duckdb.connect() as db:

        def one(sql: str) -> int:
            return int(db.execute(sql).fetchall()[0][0])

        nodes, edges, articles, passages = (
            f"'{(FOLDER / name).as_posix()}.parquet'"
            for name in ("nodes", "edges", "articles", "passages")
        )
        assert counts["nodes"] == one(f"SELECT count(*) FROM {nodes}")  # noqa: S608
        assert counts["passages"] == one(f"SELECT count(*) FROM {passages}")  # noqa: S608
        ends = f"(SELECT src AS id FROM {edges} UNION SELECT dst FROM {edges})"  # noqa: S608
        assert one(f"SELECT count(*) FROM {ends} WHERE id NOT IN (SELECT id FROM {nodes})") == 0  # noqa: S608
        assert one(f"SELECT count(*) FROM {articles} WHERE url NOT LIKE 'https://en.wiki%'") == 0  # noqa: S608
        # The totals shown for a group are exactly what can be listed inside it.
        wrong = f"""SELECT count(*) FROM {nodes} g
            WHERE g.enter IS NOT NULL AND len(g.ranges) = 0 AND g.species <> (
            SELECT count(*) FROM {nodes} s WHERE list_contains(s.types, 'Species')
            AND s.extinct IS NULL AND s.enter > g.enter AND s.enter <= g.leave)"""  # noqa: S608
        assert one(wrong) == 0
        fish = f"""SELECT count(DISTINCT s.id) - any_value(g.species) FROM {nodes} g, {nodes} s,
            generate_series(1, len(g.ranges), 2) AS part(i)
            WHERE g.name = 'Fish' AND list_contains(s.types, 'Species') AND s.extinct IS NULL
            AND s.enter >= g.ranges[i] AND s.enter <= g.ranges[i + 1]"""  # noqa: S608
        assert one(fish) == 0
        kinds = db.execute(f"SELECT DISTINCT unnest(types) FROM {nodes}").fetchall()  # noqa: S608
        relations = db.execute(f"SELECT DISTINCT rel FROM {edges}").fetchall()  # noqa: S608
    assert {kind for (kind,) in kinds} <= NODE_TYPES
    assert {relation for (relation,) in relations} <= RELATIONS
