"""The four LangChain tools the orchestrator can choose from. All are read-only.

They search only the two local databases. None of them can reach the internet.
"""

import re
from collections.abc import Sequence
from typing import Any

from langchain_core.tools import BaseTool, tool

from faunagraph.graph.relations import CountBy, Show, Status
from faunagraph.graph.store import GraphStore, Hidden, Row, spans
from faunagraph.tools.evidence import Evidence, tree_source
from faunagraph.vectors.store import Hit, PassageStore

LISTED = 40  # How many names the model reads. The page shows the complete list.
NOUNS = {"groups": "groups", "species": "species", "breeds": "breeds", "genera": "genera"}


def titled(row: Row) -> str:
    latin = row.get("scientific")
    return f"{row['name']} ({latin})" if latin and latin != row["name"] else str(row["name"])


def _passage(hit: Hit) -> Evidence:
    origin = "added by you" if not hit.url else "Wikipedia"
    return {
        "kind": "passage",
        "title": f"{hit.title}: {hit.section}",
        "text": hit.text,
        "sources": [{"title": f"{hit.title} ({origin})", "url": hit.url}],
        "ids": [hit.animal_id],
        "record": hit.passage_id,
        "data": {"revision": hit.revision},
        "score": hit.score,
    }


def _facts(row: Row) -> Evidence:
    name = row["name"]
    lineage = row["lineage"]
    around = " > ".join(titled(group) for group in lineage if group["rank"] != "unranked")
    known = {name.casefold(), str(row.get("scientific")).casefold()}
    unique = {a.casefold(): a for a in row.get("aliases", [])}
    others = [a for key, a in unique.items() if key not in known and not re.match(r"q\d+$", key)]
    species = row.get("species", 0)
    lines = [
        f"Name: {titled(row)}.",
        f"Kind of entry: {row['rank']}.",
        f"Other names: {', '.join(others[:12])}." if others else "",
        f"Belongs to: {around}." if around else "",
        f"Contains {species:,} living species." if species else "",
        f"Contains {row['extinct_species']:,} extinct species."
        if row.get("extinct_species")
        else "",
        f"Breeds in the database: {row['breeds']:,}." if row.get("breeds") else "",
        "Extinct." if row.get("extinct") else "",
        f"Conservation status: {row['status']}." if row.get("status") else "",
        f"Lives in: {', '.join(row['places'])}." if row.get("places") else "",
        f"Habitat: {', '.join(row['habitats'])}." if row.get("habitats") else "",
        f"Main food: {', '.join(row['food'])}." if row.get("food") else "",
    ]
    return {
        "kind": "facts",
        "title": f"{name}: facts",
        "text": " ".join(line for line in lines if line),
        "sources": [tree_source(row["id"], name, row.get("source"))],
        "ids": [row["id"]],
        "record": None,
        "data": {"animal": row["id"]},
        "score": 1.0,
    }


def make_tools(graph: GraphStore, passages: PassageStore) -> dict[str, BaseTool]:
    @tool
    def search_text(
        query: str, animals: list[str] | None = None, hidden: list[Hidden] | None = None
    ) -> list[Evidence]:
        """Search the saved Wikipedia text, inside some animals and their groups if given."""
        rows = [graph.animal(animal_id) for animal_id in animals or []]
        within = [part for row in rows if row for part in spans(row)]
        if animals and not within:
            return []
        return [_passage(hit) for hit in passages.search(query, within=within, hidden=hidden or [])]

    @tool
    def animal_facts(animals: list[str]) -> list[Evidence]:
        """Look up stored facts: names, group, numbers of species, status, places and food."""
        return [_facts(row) for animal_id in animals[:4] if (row := graph.animal(animal_id))]

    @tool
    def list_group(
        animal: str,
        show: Show = "groups",
        status: Status | None = None,
        place: str | None = None,
        extinct: bool | None = None,
        count_by: CountBy | None = None,
        hidden: list[Hidden] | None = None,
    ) -> list[Evidence]:
        """List or count everything inside a group, such as all ants or endangered cats."""
        row = graph.animal(animal)
        if row is None:
            return []
        limited = bool(status or place or extinct is not None)
        # "Endangered cats" means tigers too, not only the pet, which has breeds but no species.
        family = wild_family(graph, row)
        if family and (limited or count_by or show == "species"):
            row, family = family, None
        # Living animals only, unless extinct ones were asked for.
        if extinct is None and status not in ("extinct", "extinct in the wild"):
            # Fossil groups have no living species to keep to.
            extinct = False if row.get("species") or family else None
        common: dict[str, Any] = {
            "status": status, "place": place, "extinct": extinct, "hidden": hidden or [],
        }  # fmt: skip
        name = titled(row)
        # Reads as part of a sentence: "5 living, endangered species that live in Brazil".
        kind = ", ".join(
            part
            for part in ("extinct" if extinct else "living" if extinct is False else "", status)
            if part
        )
        where = f" that live in {place}" if place else ""
        source = [tree_source(row["id"], row["name"], row.get("source"))]
        if count_by:
            total, rows = graph.counts(row, count_by, **common)
            if not rows:
                return []
            text = "; ".join(f"{item['name']}: {item['count']:,}" for item in rows)
            return [
                {
                    "kind": "list",
                    "title": f"{row['name']}: species by {count_by}",
                    "text": f"{total:,} {kind} species{where} inside {name}."
                    f" By {count_by}, largest first: {text}.",
                    "sources": source,
                    "ids": [row["id"]],
                    "record": None,
                    "data": {"group": row["id"], "name": row["name"], "show": "species",
                             "total": total, "count_by": count_by, "counts": rows,
                             "status": status, "place": place, "extinct": extinct},
                    "score": 1.0,
                }
            ]  # fmt: skip
        found = []
        lists = [(row, wanted, source) for wanted in choose_lists(row, show, limited)]
        if family:
            wild = [tree_source(family["id"], family["name"], family.get("source"))]
            lists.append((family, "species", wild))
        for group, wanted, origin in lists:
            total, rows = graph.members(group, wanted, limit=LISTED, **common)
            if total:
                found.append(_list(group, wanted, total, rows, (kind, where), origin, common))
        return found

    @tool
    def compare_animals(first: str, second: str) -> list[Evidence]:
        """Find how two animals are related: the smallest group that holds both."""
        common, one, two = graph.common_group(first, second)
        if common is None:
            return []
        text = (
            f"The smallest group that holds both is {titled(common)}, a {common['rank']}. "
            + f"First line: {' > '.join(titled(row) for row in one)}. "
            + f"Second line: {' > '.join(titled(row) for row in two)}."
        )
        ends = [chain[-1] for chain in (one, two)]
        return [
            {
                "kind": "relation",
                "title": f"{ends[0]['name']} and {ends[1]['name']}: how they are related",
                "text": text,
                "sources": [tree_source(row["id"], row["name"]) for row in (common, *ends)],
                "ids": [first, second],
                "record": None,
                "data": {"common": common, "first": one, "second": two},
                "score": 1.0,
            }
        ]

    tools: list[BaseTool] = [search_text, animal_facts, list_group, compare_animals]
    return {item.name: item for item in tools}


def wild_family(graph: GraphStore, row: Row) -> Row | None:
    """The family around an animal that has breeds: the cat family for cats."""
    if not row.get("breeds"):
        return None
    around = [group for group in row["lineage"] if group["rank"] == "family"]
    return graph.animal(around[-1]["id"]) if around else None


def choose_lists(row: Row, show: Show, limited: bool) -> list[Show]:
    """What "types of X" means depends on X: breeds of dog, but groups and species of ant."""
    if row.get("breeds"):
        return ["breeds"]
    if show == "breeds":
        return []
    if not row.get("parts"):
        return []
    if limited or show == "species":
        return ["species"] if row.get("species") else ["genera"]
    return ["groups", "species"] if row.get("species", 0) else ["groups", "genera"]


def _list(
    row: Row, show: Show, total: int, rows: Sequence[Row], limits: tuple[str, str],
    source: list[Any], common: dict[str, Any],
) -> Evidence:  # fmt: skip
    noun = NOUNS[show]
    # "Living" is about species. A group is listed even if only fossils are left in it.
    kind, where = limits if show == "species" else ("", "")
    described = f"{kind} {noun}{where}".strip()
    listed = "; ".join(
        titled(item) + (f" - {item['species']:,} species" if show == "groups" else "")
        for item in rows
    )
    order = "largest" if show == "groups" else "best known"
    cut = f"The {len(rows)} {order}" if total > len(rows) else "All of them"
    return {
        "kind": "list",
        "title": f"{row['name']}: {noun}",
        "text": f"{total:,} {described} inside {titled(row)}. {cut}: {listed}.",
        "sources": source,
        "ids": [row["id"]],
        "record": None,
        "data": {
            "group": row["id"], "name": row["name"], "show": show, "total": total,
            "status": common["status"], "place": common["place"], "extinct": common["extinct"],
        },
        "score": 1.0,
    }  # fmt: skip
