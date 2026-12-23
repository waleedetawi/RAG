"""Runs against the real databases: `uv run pytest -m integration`."""

from collections.abc import Iterator

import pytest
from neo4j import Driver, GraphDatabase
from neo4j.exceptions import Neo4jError
from qdrant_client import QdrantClient

from faunagraph.config import Settings
from faunagraph.custom import CustomAnimalError, CustomAnimals
from faunagraph.graph.store import GraphStore, Hidden
from faunagraph.tools.toolbox import make_tools
from faunagraph.vectors.embedder import Embedder
from faunagraph.vectors.store import PassageStore

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def driver() -> Iterator[Driver]:
    settings = Settings()
    auth = ("neo4j", settings.neo4j_password.get_secret_value())
    with GraphDatabase.driver(settings.neo4j_uri, auth=auth) as opened:
        yield opened


@pytest.fixture(scope="module")
def graph(driver: Driver) -> GraphStore:
    store = GraphStore(driver)
    if not store.is_ready():
        pytest.skip("The graph is not loaded.")
    return store


@pytest.fixture(scope="module")
def embedder() -> Embedder:
    return Embedder(Settings().embedding_model)


@pytest.fixture(scope="module")
def passages(embedder: Embedder) -> PassageStore:
    store = PassageStore(QdrantClient(url=Settings().qdrant_url, timeout=60), embedder)
    if store.count() == 0:
        pytest.skip("No text is indexed.")
    return store


def one(graph: GraphStore, name: str) -> dict[str, object]:
    found = graph.animal(graph.find(name)[0].id)
    assert found is not None
    return found


def test_the_read_path_cannot_write(graph: GraphStore) -> None:
    with pytest.raises(Neo4jError, match=r"(?i)read access mode"):
        graph._read("CREATE (n:ShouldNotExist) RETURN n")
    assert graph._read("MATCH (n:ShouldNotExist) RETURN n") == []


def test_names_with_search_syntax_are_harmless(graph: GraphStore) -> None:
    for name in ['" OR *:*', "Père David's deer", "AC/DC (~", "", "???"]:
        assert isinstance(graph.find(name), list)


# What people type, and the scientific name it must reach. Checked by hand.
NAMES = [
    ("ants", "Formicidae"), ("bees", "Anthophila"), ("butterflies", "Papilionoidea"),
    ("spiders", "Araneae"), ("sharks", "Selachii"), ("birds", "Aves"),
    ("mammals", "Mammalia"), ("bats", "Chiroptera"), ("owls", "Strigiformes"),
    ("penguins", "Spheniscidae"), ("whales", "Cetacea"), ("elephants", "Elephantidae"),
    ("lion", "Panthera leo"), ("tiger", "Panthera tigris"), ("wolf", "Canis lupus"),
    ("bullet ant", "Paraponera clavata"), ("giant panda", "Ailuropoda melanoleuca"),
    ("polar bear", "Ursus maritimus"), ("honey bee", "Apis"), ("axolotl", "Ambystoma mexicanum"),
    ("platypus", "Ornithorhynchus anatinus"), ("emperor penguin", "Aptenodytes forsteri"),
    ("Greenland shark", "Somniosus microcephalus"), ("blue whale", "Balaenoptera musculus"),
    ("komodo dragon", "Varanus komodoensis"),
    ("snails", "Gastropoda"), ("worm", "Annelida"), ("jellyfish", "Scyphozoa"),
    ("eagle", "Accipitridae"), ("tuna", "Thunnini"), ("monarch butterfly", "Danaus plexippus"),
]  # fmt: skip


@pytest.mark.parametrize(("said", "latin"), NAMES)
def test_everyday_names_reach_the_right_animal(graph: GraphStore, said: str, latin: str) -> None:
    assert one(graph, said)["scientific"] == latin


# Animal, and a group it must belong to. Checked by hand.
GROUPS = [
    ("bullet ant", "Formicidae"), ("lion", "Felidae"), ("wolf", "Canidae"), ("dog", "Mammalia"),
    ("cat", "Felidae"), ("horse", "Mammalia"), ("sheep", "Bovidae"), ("cattle", "Bovidae"),
    ("dolphins", "Mammalia"), ("penguins", "Aves"), ("octopus", "Mollusca"),
    ("spiders", "Arthropoda"), ("salmon", "Chordata"), ("human", "Primates"),
]  # fmt: skip


@pytest.mark.parametrize(("name", "group"), GROUPS)
def test_animals_are_in_the_right_group(graph: GraphStore, name: str, group: str) -> None:
    lineage = graph.lineage(str(one(graph, name)["id"]))
    assert group in [row["scientific"] for row in lineage]


def test_a_list_can_be_read_to_the_end_without_gaps_or_repeats(graph: GraphStore) -> None:
    cats = one(graph, "Felidae")
    total, _ = graph.members(cats, "species", extinct=False)
    assert total == cats["species"]
    assert total >= 30
    seen: list[str] = []
    while len(seen) < total:
        _, rows = graph.members(cats, "species", extinct=False, offset=len(seen), limit=7)
        assert rows
        seen += [row["id"] for row in rows]
    assert len(set(seen)) == total


def test_every_ant_group_adds_up(graph: GraphStore) -> None:
    ants = one(graph, "ants")
    total, parts = graph.members(ants, "groups", limit=100)
    assert total == len(parts)
    assert sum(part["species"] for part in parts) <= int(str(ants["species"]))
    assert int(str(ants["species"])) > 10_000


def test_filters_only_return_what_matches(graph: GraphStore) -> None:
    mammals = one(graph, "mammals")
    total, rows = graph.members(mammals, "species", status="threatened", place="Madagascar")
    assert total > 10
    assert {row["status"] for row in rows} <= {"vulnerable", "endangered", "critically endangered"}
    _, found = graph.members(one(graph, "bears"), "species", text="polar")
    assert "Ursus maritimus" in [row["scientific"] for row in found]


def test_two_animals_meet_in_their_smallest_shared_group(graph: GraphStore) -> None:
    lion, tiger, wolf = (str(one(graph, name)["id"]) for name in ("lion", "tiger", "wolf"))
    common, _, _ = graph.common_group(lion, tiger)
    assert common is not None and common["scientific"] == "Panthera"
    common, _, _ = graph.common_group(lion, wolf)
    assert common is not None and common["scientific"] == "Carnivora"


def test_dog_breeds_are_listed(graph: GraphStore) -> None:
    total, rows = graph.members(one(graph, "dog"), "breeds")
    assert total > 500
    assert rows[0]["rank"] == "breed"


def test_text_search_stays_inside_a_group(graph: GraphStore, passages: PassageStore) -> None:
    ants = graph.find("ants")[0]
    group = Hidden(ants.id, ants.enter, ants.leave)
    inside = passages.search("very painful sting", within=[group])
    assert inside and all(group.covers(hit.animal_id, hit.enter) for hit in inside)
    outside = passages.search("very painful sting of an ant", hidden=[group])
    assert outside and not any(group.covers(hit.animal_id, hit.enter) for hit in outside)


def test_an_invented_animal_can_be_found_hidden_and_removed(
    driver: Driver, graph: GraphStore, passages: PassageStore, embedder: Embedder
) -> None:
    custom = CustomAnimals(driver, graph, passages, embedder)
    name = "Integration test zorble"
    text = "The zorble drinks only cold mint tea and sleeps for exactly 41 minutes a day."
    made = custom.add(name, "ant", text)
    try:
        found = graph.find(name)[0]
        assert found.id == made["id"]
        assert "Formicidae" in [row["scientific"] for row in graph.lineage(found.id)]
        tool = make_tools(graph, passages)["search_text"]
        hits = tool.invoke({"query": "how long does the zorble sleep", "animals": [found.id]})
        assert "41 minutes" in hits[0]["text"]
        ants = graph.find("ants")[0]
        assert graph.find(name, [Hidden(ants.id, ants.enter, ants.leave)])[:1] != [found]
        with pytest.raises(CustomAnimalError, match="already"):
            custom.add(name, "ant", text)
        with pytest.raises(CustomAnimalError, match="no group"):
            custom.add("Another zorble", "zzzzqqq", text)
    finally:
        assert custom.remove(made["id"])
    assert passages.record(made["record"]) is None
    assert not custom.remove("4CGXP")  # Real animals cannot be removed.
