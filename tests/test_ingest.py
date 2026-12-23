import json
import zipfile
from collections.abc import Container
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from faunagraph.ingest import build as build_module
from faunagraph.ingest import wikipedia
from faunagraph.ingest.build import InvalidBuildError, build, load_wanted
from faunagraph.ingest.col import TABLES, convert
from faunagraph.ingest.files import atomic_path, write_json
from faunagraph.ingest.places import clean_places
from faunagraph.ingest.tree import choose_parents, number
from faunagraph.ingest.wikidata import QUERIES, BadResponseError, Query, fetch, parse_value

WD = "<http://www.wikidata.org/entity/{}>"
QUERY = Query("test", "SELECT ?s ?o WHERE {}")
GOOD = f"?s\t?o\n{WD.format('Q1')}\t{WD.format('Q2')}\n"


def quiet(_: str) -> None:
    pass


# --- Saving ---------------------------------------------------------------------------


def test_a_crash_while_writing_leaves_no_file(tmp_path: Path) -> None:
    with pytest.raises(KeyboardInterrupt), atomic_path(tmp_path / "out") as path:
        path.write_text("half")
        raise KeyboardInterrupt
    assert list(tmp_path.iterdir()) == []


# --- Wikidata -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (WD.format("Q42"), "Q42"),
        ('"Amélie"@en', "Amélie"),
        (r'"Say \"hi\"\tnow"@en', 'Say "hi"\tnow'),
        (
            '"2001-07-20T00:00:00Z"^^<http://www.w3.org/2001/XMLSchema#dateTime>',
            "2001-07-20T00:00:00Z",
        ),
        ("1999-01-01T00:00:00Z", "1999-01-01T00:00:00Z"),
        ('"Dwayne "The Rock" Johnson"@en', 'Dwayne "The Rock" Johnson'),
        ("125", "125"),
        ("_:bn123", None),
        ("<http://www.wikidata.org/entity/L162427-S1>", None),
        ("<http://commons.wikimedia.org/wiki/Special:FilePath/A%20lion.jpg>", "A%20lion.jpg"),
    ],
)
def test_values_are_read(raw: str, expected: str | None) -> None:
    assert parse_value(raw) == expected


def test_error_text_inside_a_result_is_not_taken_as_data() -> None:
    with pytest.raises(BadResponseError):
        parse_value("!!!!>># An error has occurred")


def client_with(*replies: httpx.Response) -> httpx.Client:
    queue = iter(replies)
    return httpx.Client(transport=httpx.MockTransport(lambda _: next(queue)))


def test_waits_as_long_as_the_service_asks(tmp_path: Path) -> None:
    waits: list[float] = []
    client = client_with(
        httpx.Response(429, headers={"Retry-After": "175"}), httpx.Response(200, text=GOOD)
    )
    assert fetch(client, QUERY, tmp_path / "a.parquet", waits.append, quiet) == 1
    assert waits == [176]


def test_a_broken_result_is_retried_and_never_saved(tmp_path: Path) -> None:
    target = tmp_path / "a.parquet"
    client = client_with(*[httpx.Response(200, text=GOOD + "cut off")] * 2)
    with pytest.raises(BadResponseError):
        fetch(client, QUERY, target, lambda _: None, quiet, attempts=2)
    assert not target.exists()


# --- Wikipedia ------------------------------------------------------------------------


def article(qid: str, revision: int = 1) -> tuple[dict[str, Any], dict[str, Any]]:
    url = f"https://en.wikipedia.org/wiki/{qid}"
    return (
        {"qid": qid, "title": qid, "url": url, "revision": revision},
        {
            "qid": qid,
            "revision": revision,
            "position": 0,
            "title": qid,
            "section": "Abstract",
            "text": f"About {qid}, version {revision}",
        },
    )


def test_a_stopped_download_resumes_without_loss_or_repeats(tmp_path: Path) -> None:
    names = [f"shard_{i}.parquet" for i in range(5)]
    write_json(tmp_path / "manifest.json", {"shards": names})
    read_log: list[str] = []
    crash = True

    def read(path: str, _: Container[str]) -> tuple[wikipedia.Rows, wikipedia.Rows]:
        if crash and path == names[2]:
            raise KeyboardInterrupt
        read_log.append(path)
        found = [article(f"{path[6]}{n}") for n in range(2)]
        return [a for a, _ in found], [p for _, p in found]

    with pytest.raises(KeyboardInterrupt):
        wikipedia.download_articles(tmp_path, set(), 4, quiet, read)
    crash = False
    used = wikipedia.download_articles(tmp_path, set(), 4, quiet, read)

    assert used == ["shard_0", "shard_1", "shard_2", "shard_3"]
    assert read_log == names[:4]


def test_a_shard_without_its_article_list_is_not_complete(tmp_path: Path) -> None:
    write_json(tmp_path / "manifest.json", {"shards": ["shard_0.parquet"]})
    (tmp_path / "shard_0.passages.parquet").write_text("left by a crash")

    def read(_: str, __: Container[str]) -> tuple[wikipedia.Rows, wikipedia.Rows]:
        found = article("Q1")
        return [found[0]], [found[1]]

    wikipedia.download_articles(tmp_path, set(), None, quiet, read)
    assert pq.read_table(tmp_path / "shard_0.passages.parquet").num_rows == 1


def test_an_outage_is_waited_out(tmp_path: Path) -> None:
    write_json(tmp_path / "manifest.json", {"shards": ["shard_0.parquet"]})
    waits: list[float] = []

    def read(_: str, __: Container[str]) -> tuple[wikipedia.Rows, wikipedia.Rows]:
        if len(waits) < 2:
            raise httpx.ReadTimeout("slow")
        return [article("Q1")[0]], [article("Q1")[1]]

    wikipedia.download_articles(tmp_path, set(), None, quiet, read, waits.append)
    assert waits == [30, 60]


# --- Tree -----------------------------------------------------------------------------


def test_a_group_is_one_range_and_counts_its_species() -> None:
    links = [("ants", "root"), ("a1", "ants"), ("a2", "ants"), ("bees", "root"), ("b1", "bees")]
    places = number("root", choose_parents("root", links, {}), {"a1", "b1"}, {"a2"})
    ants = places["ants"]
    assert (ants.species, ants.extinct_species) == (1, 1)
    assert (places["root"].species, places["root"].enter) == (2, 0)
    inside = {q for q, p in places.items() if ants.enter < p.enter <= ants.leave}
    assert inside == {"a1", "a2"}
    assert places["a1"].enter == places["a1"].leave


def test_a_loop_is_broken_by_another_parent_or_left_out() -> None:
    links = [("a", "b"), ("b", "a"), ("b", "root"), ("x", "y"), ("y", "x")]
    assert choose_parents("root", links, {"a": 9}) == {"a": "b", "b": "root"}


# --- Build ----------------------------------------------------------------------------


@pytest.fixture
def sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    monkeypatch.setattr(build_module, "PET_PARENTS", {"Q144": "Canis"})
    monkeypatch.setattr(build_module, "BREED_PARENTS", {"Q39367": "Q144"})
    monkeypatch.setattr(build_module, "EVERYDAY", {"ant": "Formicidae"})
    monkeypatch.setattr(build_module, "TOGETHER", {"group-mix": ("Mix", ["Formicidae", "Canis"])})
    monkeypatch.setattr(build_module, "MAIN_ARTICLES", {"Mix": "group-mix"})
    monkeypatch.setattr(build_module, "MORE_ARTICLES", {"Pup": "Canis"})
    col, facts, wiki = (tmp_path / name for name in ("col", "facts", "wiki"))
    for folder in (col, facts):
        folder.mkdir()
    tables: dict[str, list[tuple[str | None, ...]]] = {
        "NameUsage": [
            ("N", None, "accepted", "Animalia", "kingdom", None),
            ("P", None, "accepted", "Plantae", "kingdom", None),
            ("P1", "P", "accepted", "Rosa alba", "species", None),
            ("F", "N", "accepted", "Formicidae", "family", None),
            ("F1", "F", "accepted", "Paraponera (Paraponera) clavata", "species", "false"),
            ("F2", "F", "provisionally accepted", "Formica alta", "species", "true"),
            ("F3", "F1", "synonym", "Formica clavata", "species", None),
            ("C", "N", "accepted", "Canis", "genus", None),
            ("C1", "C", "accepted", "Canis lupus", "species", None),
            # The same ID as the dog on Wikidata, and a moth with the same name as the bees.
            ("Q144", "N", "accepted", "Mollis maris", "species", None),
            ("L", "N", "accepted", "Lepidoptera", "order", None),
            ("H", "N", "accepted", "Hymenoptera", "order", None),
            ("H1", "H", "accepted", "Apis alpinus", "species", None),
            ("L1", "L", "accepted", "Anthophila", "genus", None),
        ],
        "VernacularName": [("C1", "Wolf", "eng"), ("C1", "Loup", "fra")],
        "Distribution": [
            ("F1", None, "Brazil", "text", None),
            ("C1", None, "Brazil", "text", "introduced"),
        ],
        "SpeciesInteraction": [("F1", "Pentaclethra", "eats")],
    }
    for name, columns in TABLES.items():
        found = tables[name]
        text = pa.schema([(column, pa.string()) for column in columns])
        values = [[row[i] for row in found] for i in range(len(columns))]
        pq.write_table(pa.table(values, schema=text), col / f"{name}.parquet")
    rows: dict[str, list[tuple[str, str]]] = {
        "parent": [("Q7", "Q1"), ("Q8", "Q7"), ("Q9", "Q7"), ("Q18", "Q149"), ("Q50", "Q51"),
                   ("Q51", "Q7"), ("Q60", "Q61"), ("Q62", "Q61")],
        "taxon_scientific": [("Q7", "Formicidae"), ("Q8", "Formica clavata"),
                             ("Q9", "Paraponera clavata"), ("Q18", "Canis lupus"),
                             ("Q149", "Canis"), ("Q50", "Fossilia rex"), ("Q51", "Fossilia"),
                             ("Q60", "Anthophila"), ("Q61", "Hymenoptera"),
                             ("Q62", "Apis alpina")],
        "taxon_col": [("Q7", "OLD-ID"), ("Q18", "C1")],
        "taxon_rank": [("Q50", "Q7432"), ("Q61", "Q36602"), ("Q62", "Q7432")],
        "taxon_status": [("Q9", "Q211005")],
        "taxon_picture": [("Q9", "Ant.jpg")],
        "taxon_popularity": [("Q9", "40"), ("Q8", "3"), ("Q18", "120")],
        "pet_label_en": [("Q144", "dog")],
        "breed_kind": [("Q200", "Q39367"), ("Q201", "Q999")],
        "breed_label_mul": [("Q200", "Saluki")],
        "thing_label_en": [("Q211005", "Least Concern"), ("Q7432", "species"), ("Q155", "brazil"),
                           ("Q36602", "order")],
        "rel_LIVES_IN_P183": [("Q9", "Q155")],
    }  # fmt: skip
    for query in QUERIES:
        data = rows.get(query.name, [])
        schema = pa.schema([("s", pa.string()), ("o", pa.string())])
        table = pa.table([[r[0] for r in data], [r[1] for r in data]], schema=schema)
        pq.write_table(table, facts / f"{query.name}.parquet")
    bullet = article("Q9", 2)
    bullet[0]["title"] = "Bullet ant (insect)"
    mix, pup = article("Q900"), article("Q901")
    mix[0]["title"], pup[0]["title"] = "Mix", "Pup"
    for shard, saved in {
        "a": [
            article("Q9", 1),
            article("Q8"),
            article("Q50"),
            article("Q144"),
            article("Q60"),
            article("Q62"),
        ],
        "b": [bullet, mix, pup],
    }.items():
        wikipedia.save_shard(wiki, shard, [f[0] for f in saved], [f[1] for f in saved])
    return col, facts, wiki


def rows_of(path: Path, sql: str) -> list[Any]:
    return duckdb.connect().execute(sql.replace("$", f"'{path.as_posix()}'")).fetchall()


def test_three_sources_become_one_tree(sources: tuple[Path, Path, Path], tmp_path: Path) -> None:
    out = tmp_path / "out"
    report = build(*sources, ["a", "b"], out)
    nodes = {
        row[0]: row[1:]
        for row in rows_of(
            out / "nodes.parquet",
            "SELECT id, name, rank, parent, species, source FROM $ WHERE enter IS NOT NULL",
        )
    }
    colo = "Catalogue of Life"
    assert nodes == {
        "N": ("Animalia", "kingdom", None, 4, colo),
        "F": ("Formicidae", "family", "N", 1, colo),
        "F1": ("Bullet ant", "species", "F", 0, colo),
        "F2": ("Formica alta", "species", "F", 0, colo),
        "C": ("Canis", "genus", "N", 1, colo),
        "C1": ("Wolf", "species", "C", 0, colo),
        "Q144": ("Mollis maris", "species", "N", 0, colo),
        "L": ("Lepidoptera", "order", "N", 0, colo),
        "L1": ("Anthophila", "genus", "L", 0, colo),
        "H": ("Hymenoptera", "order", "N", 1, colo),
        "H1": ("Q62", "species", "H", 0, colo),
        # Only on Wikidata: a fossil, the bees, a pet and its breed.
        "wd-Q50": ("Q50", "species", "F", 0, "Wikidata"),
        "wd-Q60": ("Q60", "group", "H", 0, "Wikidata"),
        "wd-Q144": ("Q144", "domestic animal", "C", 0, "Wikidata"),
        "wd-Q200": ("Saluki", "breed", "wd-Q144", 0, "Wikidata"),
        "group-mix": ("Mix", "group", "N", 2, "Several groups of the Catalogue of Life"),
    }
    assert (report["living_species"], report["extinct_species"]) == (4, 1)
    assert json.loads((out / "report.json").read_text(encoding="utf-8")) == report


def test_names_and_places_from_every_source_are_joined(
    sources: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    out = tmp_path / "out"
    build(*sources, ["a", "b"], out)
    found = dict(rows_of(out / "nodes.parquet", "SELECT id, aliases FROM $ WHERE id IN ('F','C1')"))
    assert "ant" in found["F"]
    assert "Wolf" in found["C1"] and "Loup" not in found["C1"]
    # "Brazil" and "brazil" are one place, and introduced animals are not counted as native.
    places = "SELECT count(*), count(DISTINCT dst) FROM $ WHERE rel = 'LIVES_IN'"
    assert rows_of(out / "edges.parquet", places) == [(1, 1)]


def test_a_joke_name_is_not_used(sources: tuple[Path, Path, Path], tmp_path: Path) -> None:
    _, facts, wiki = sources
    # The wolf has no article here, so only the Catalogue of Life may name it.
    names = [("Q62", "Don Hugo"), ("Q62", "alpine bee"), ("Q18", "A Joke")]
    table = pa.table({"s": [name[0] for name in names], "o": [name[1] for name in names]})
    pq.write_table(table, facts / "taxon_common.parquet")
    bee = article("Q62", 2)
    bee[0]["title"], bee[1]["text"] = "Apis alpina", "Apis alpina, the alpine bee, lives high up."
    wikipedia.save_shard(wiki, "c", [bee[0]], [bee[1]])
    build(*sources, ["a", "b", "c"], tmp_path / "out")
    sql = "SELECT id, name FROM $ WHERE id IN ('H1', 'C1')"
    found = dict(rows_of(tmp_path / "out" / "nodes.parquet", sql))
    assert found == {"H1": "Alpine bee", "C1": "Wolf"}


def test_an_article_under_an_older_name_still_belongs_to_its_animal(
    sources: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    out = tmp_path / "out"
    build(*sources, ["a", "b"], out)
    owners = dict(rows_of(out / "articles.parquet", "SELECT qid, animal_id FROM $"))
    assert owners == {
        "Q8": "F1", "Q9": "F1", "Q50": "wd-Q50", "Q60": "wd-Q60", "Q62": "H1", "Q144": "wd-Q144",
        "Q900": "group-mix", "Q901": "C",
    }  # fmt: skip
    texts = dict(rows_of(out / "passages.parquet", "SELECT passage_id, text FROM $"))
    assert texts["Q9-0"] == "About Q9, version 2"


def test_an_everyday_group_covers_all_of_its_parts(
    sources: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    out = tmp_path / "out"
    build(*sources, ["a", "b"], out)
    sql = "SELECT id, enter, leave, ranges FROM $ WHERE enter IS NOT NULL"
    rows = {row[0]: row[1:] for row in rows_of(out / "nodes.parquet", sql)}
    parts = [n for part in ("F", "C") for n in rows[part][:2]]
    assert rows["group-mix"][2] == parts
    included = rows_of(out / "edges.parquet", "SELECT dst FROM $ WHERE rel = 'INCLUDES'")
    assert sorted(included) == [("C",), ("F",)]


def test_place_notes_become_plain_places() -> None:
    notes = ["ZA", "South Africa (W-Cape Prov.)", "Brazil Southeast", "84", "CHC-YN", "USA"]
    found = clean_places([*notes, *["Brazil Southeast"] * 30])
    assert found["ZA"] == found["South Africa (W-Cape Prov.)"] == ["South Africa"]
    assert found["Brazil Southeast"] == ["Brazil", "Brazil Southeast"]
    assert found["USA"] == ["United States"]
    assert "84" not in found and "CHC-YN" not in found


def test_everyday_articles_wait_when_asked_and_continue_after_a_stop(tmp_path: Path) -> None:
    page = {
        "extract": "Snakes are long reptiles without legs, found on most continents of the world."
        "\n\n== Diet ==\nAll snakes are strictly carnivorous and swallow their prey whole.",
        "pageprops": {"wikibase_item": "Q2102"},
        "revisions": [{"revid": 7}],
        "fullurl": "https://en.wikipedia.org/wiki/Snake",
    }
    good = httpx.Response(200, json={"query": {"pages": [page]}})
    waits: list[float] = []
    client = client_with(httpx.Response(429, headers={"Retry-After": "31"}), good)
    wikipedia.download_everyday(tmp_path, ["Snake"], client, quiet, waits.append)
    assert waits == [1, 32]
    sections = rows_of(tmp_path / "everyday.passages.parquet", "SELECT section FROM $")
    assert sections == [("Abstract",), ("Diet",)]
    (tmp_path / "everyday.articles.parquet").unlink()
    wikipedia.download_everyday(tmp_path, ["Snake"], client_with(), quiet, waits.append)
    assert len(rows_of(tmp_path / "everyday.articles.parquet", "SELECT * FROM $")) == 1


def test_invalid_data_is_not_published(sources: tuple[Path, Path, Path], tmp_path: Path) -> None:
    bad, passage = article("Q9", 9)
    wikipedia.save_shard(sources[2], "c", [{**bad, "url": "https://example.test"}], [passage])
    with pytest.raises(InvalidBuildError, match="source link"):
        build(*sources, ["c"], tmp_path / "out")
    assert not (tmp_path / "out" / "nodes.parquet").exists()


def test_a_missing_everyday_animal_stops_the_build(
    sources: tuple[Path, Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_module, "EVERYDAY", {"yeti": "Yetidae"})
    with pytest.raises(InvalidBuildError, match="Yetidae"):
        build(*sources, ["a"], tmp_path / "out")


def test_articles_to_keep(sources: tuple[Path, Path, Path], tmp_path: Path) -> None:
    wanted = load_wanted(sources[1])
    assert {"Q9", "Q50", "Q200", "Q144"} <= wanted
    assert "Q155" not in wanted


def test_the_archive_is_unpacked_with_quotes_intact(tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / "coldp.zip", "w") as archive:
        for name, columns in TABLES.items():
            header = "\t".join(["col:extra", *(f"col:{column}" for column in columns)])
            line = "\t".join(['say "hi', *(f'{column} "x' for column in columns)])
            archive.writestr(f"{name}.tsv", f"{header}\n{line}\n")
        archive.writestr("metadata.yaml", "doi: 10.1/x\nversion: '1'\nother: y\n")
    convert(tmp_path / "coldp.zip", tmp_path, quiet)
    assert rows_of(tmp_path / "NameUsage.parquet", "SELECT scientificName FROM $") == [
        ('scientificName "x',)
    ]
    assert json.loads((tmp_path / "about.json").read_text(encoding="utf-8"))["doi"] == "10.1/x"
