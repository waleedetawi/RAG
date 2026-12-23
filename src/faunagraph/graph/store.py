"""Read-only questions for the animal family tree.

Every query is written here in full. Callers can only supply values, never query text.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, LiteralString

from neo4j import READ_ACCESS, Driver, Query

from faunagraph.graph.relations import THREATENED, CountBy, Show

TIMEOUT = 20.0
Row = dict[str, Any]
IRREGULAR = {
    "mice": "mouse", "geese": "goose", "oxen": "ox", "wolves": "wolf", "calves": "calf",
    "lice": "louse", "people": "human", "cattle": "cattle", "octopi": "octopus",
}  # fmt: skip


@dataclass(frozen=True)
class Candidate:
    id: str
    name: str
    scientific: str | None
    rank: str
    popularity: int
    enter: float
    leave: float

    @property
    def label(self) -> str:
        latin = self.scientific if self.scientific != self.name else None
        return f"{self.name} ({', '.join(part for part in (latin, self.rank) if part)})"


@dataclass(frozen=True)
class Hidden:
    """An animal the user has hidden for a test, with everything inside its group."""

    id: str
    enter: float
    leave: float

    def covers(self, animal_id: str, enter: float | None) -> bool:
        inside = enter is not None and self.enter < enter <= self.leave
        return animal_id == self.id or inside


def spans(row: Row) -> list[Hidden]:
    """The part or parts of the tree that belong to an animal.

    Most groups are one range. Everyday groups such as fish are several scientific groups.
    """
    numbers = row.get("ranges") or []
    parts = [
        # Half a step back, so that the part itself is included too.
        Hidden(row["id"], first - 0.5, last)
        for first, last in zip(numbers[::2], numbers[1::2], strict=True)
    ]
    return [Hidden(row["id"], row["enter"], row["leave"]), *parts]


def normalise(name: str) -> str:
    """Compare names without case, accents or punctuation."""
    letters = unicodedata.normalize("NFKD", name.casefold())
    plain = "".join(letter for letter in letters if not unicodedata.combining(letter))
    return re.sub(r"[^\w]+", " ", plain.replace("'", "").replace("\u2019", "")).strip()


def spellings(name: str) -> list[str]:
    """People ask about ants, wolves and butterflies. The database has ant, wolf and butterfly."""
    base = normalise(name)
    if not base:
        return []
    *start, last = base.split()
    forms = [last]
    if last in IRREGULAR:
        forms.append(IRREGULAR[last])
    elif last.endswith("ies") and len(last) > 4:
        forms += [last[:-3] + "y", last[:-1]]
    elif last.endswith(("ches", "shes", "xes", "sses", "oes")):
        forms += [last[:-2], last[:-1]]
    elif last.endswith("s") and not last.endswith(("ss", "us", "is")) and len(last) > 3:
        forms.append(last[:-1])
    else:
        forms.append(last + "s")
    return list(dict.fromkeys(" ".join([*start, form]) for form in forms))


# The animals inside a group, optionally limited. `node` is the group itself.
INSIDE: LiteralString = """
    WHERE a.enter > part.first AND a.enter <= part.last
        AND ($extinct IS NULL OR coalesce(a.extinct, false) = $extinct)
        AND ($status IS NULL OR a.status IN $status)
        AND ($place IS NULL OR EXISTS { (a)-[:LIVES_IN]->(p:Place) WHERE p.key IN $place })
        AND ($text IS NULL OR toLower(a.name) CONTAINS $text
            OR toLower(coalesce(a.scientific, '')) CONTAINS $text)
        AND none(h IN $hidden WHERE a.id = h.id OR (a.enter > h.enter AND a.enter <= h.leave))
"""
SHORT: LiteralString = """
    RETURN a.id AS id, a.name AS name, a.scientific AS scientific, a.rank AS rank,
        a.status AS status, coalesce(a.extinct, false) AS extinct, a.picture AS picture,
        coalesce(a.species, 0) AS species, a.enter AS enter, a.leave AS leave,
        coalesce(a.has_article, false) AS has_article
"""
# The parts directly inside a group. Everyday groups list the scientific groups they are made of.
DIRECT: LiteralString = """
    MATCH (g:Entity {id: $id})
    MATCH (g)-[link:IN_GROUP|INCLUDES]-(sub)
    WHERE (type(link) = 'IN_GROUP') = (endNode(link) = g)
"""
# Science puts all mammals into two groups, which is no help to someone who asks for types of
# mammal. When there are only a few parts, the next familiar level is shown instead.
LEVELS = ["class", "order", "family", "genus"]
FEW = 4
BIG = 100_000  # Above this many species, the best known are found from their own index.

MATCH: dict[str, LiteralString] = {
    "species": "UNWIND $parts AS part MATCH (a:Species)",
    "breeds": "UNWIND $parts AS part MATCH (a:Breed)",
    "genera": "UNWIND $parts AS part MATCH (a:Animal {rank: 'genus'})",
    "level": "UNWIND $parts AS part MATCH (a:Animal {rank: $level})",
    "groups": DIRECT + "WITH sub AS a, {first: -1, last: 9999999} AS part",
}
ORDER: dict[str, LiteralString] = {
    "species": " ORDER BY coalesce(a.popularity, 0) DESC, a.name",
    "breeds": " ORDER BY coalesce(a.popularity, 0) DESC, a.name",
    "genera": " ORDER BY coalesce(a.popularity, 0) DESC, a.name",
    "groups": " ORDER BY coalesce(a.species, 0) DESC, coalesce(a.popularity, 0) DESC, a.name",
}


BEST_KNOWN: LiteralString = """
    MATCH (a:Species) USING INDEX a:Species(popularity) WHERE a.popularity > 0
    WITH a, $parts AS parts ORDER BY a.popularity DESC
    UNWIND parts AS part WITH a, part
"""
BEST_KNOWN_ORDER: LiteralString = " WITH a SKIP $offset LIMIT $limit"


class GraphStore:
    def __init__(self, driver: Driver) -> None:
        self._driver = driver

    def _read(self, query: LiteralString, **values: Any) -> list[Row]:
        with self._driver.session(default_access_mode=READ_ACCESS) as session:
            return session.run(Query(query, timeout=TIMEOUT), values).data()

    def is_ready(self) -> bool:
        return bool(self._read("MATCH (b:Build) RETURN b.name AS name"))

    def totals(self) -> Row:
        rows = self._read(
            """
            MATCH (n:Animal) WHERE n.enter = 0
            RETURN n.species AS species, n.extinct_species AS extinct_species
            """
        )
        return rows[0] if rows else {"species": 0, "extinct_species": 0}

    # --- Names to IDs -----------------------------------------------------------------

    def find(self, name: str, hidden: Sequence[Hidden] = (), limit: int = 5) -> list[Candidate]:
        """Best matches first: exact names before partial ones, then the better known."""
        forms = spellings(name)
        if not forms:
            return []
        rows = self._read(
            """
            CALL db.index.fulltext.queryNodes('animal_names', $words, {limit: 20000})
            YIELD node
            // Hundreds of beetles are called Platypus something, so whole names come first.
            WITH node, toLower(node.name) IN $forms
                OR any(other IN coalesce(node.aliases, []) WHERE toLower(other) IN $forms) AS whole
            ORDER BY whole DESC, node.popularity DESC LIMIT 400
            RETURN node.id AS id, node.name AS name, node.scientific AS scientific,
                coalesce(node.aliases, []) AS aliases, node.rank AS rank,
                coalesce(node.popularity, 0) AS popularity, node.enter AS enter,
                node.leave AS leave
            """,
            words=" OR ".join(
                "(" + " AND ".join(f'"{word}"' for word in form.split()) + ")" for form in forms
            ),
            forms=[*forms, name.casefold().strip()],
        )
        targets = set(forms)

        def rank(row: Row) -> tuple[bool, int, bool]:
            main = {normalise(row["name"]), normalise(row["scientific"] or "")} & targets
            alias = any(normalise(other) in targets for other in row["aliases"])
            # Obscure species can be called just "Snail", so being well known counts most.
            return (bool(main) or alias, row["popularity"] * (3 if main else 1), bool(main))

        rows = [r for r in rows if not any(h.covers(r["id"], r["enter"]) for h in hidden)]
        rows.sort(key=rank, reverse=True)
        best = rank(rows[0])[0] if rows else False
        return [
            Candidate(**{key: r[key] for key in Candidate.__dataclass_fields__})
            for r in rows
            if rank(r)[0] == best
        ][:limit]

    # --- One animal -------------------------------------------------------------------

    def animal(self, animal_id: str) -> Row | None:
        """Everything stored about one animal, with the groups it belongs to."""
        rows = self._read(
            """
            MATCH (n:Entity {id: $id})
            RETURN properties(n) AS stored, 'Breed' IN labels(n) AS is_breed,
                COLLECT { MATCH (n)-[:LIVES_IN]->(p) RETURN p.name ORDER BY p.name LIMIT 60 }
                    AS places,
                COLLECT { MATCH (n)-[:HAS_HABITAT]->(p) RETURN p.name ORDER BY p.name LIMIT 20 }
                    AS habitats,
                COLLECT { MATCH (n)-[:EATS]->(p) RETURN p.name ORDER BY p.name LIMIT 20 }
                    AS food,
                COUNT { (n)<-[:IN_GROUP]-(:Breed) } AS breeds,
                COUNT { (n)<-[:IN_GROUP]-(:Animal) } + COUNT { (n)-[:INCLUDES]->() } AS parts
            """,
            id=animal_id,
        )
        if not rows:
            return None
        row = rows[0]
        return {**row.pop("stored"), **row, "lineage": self.lineage(animal_id)}

    def lineage(self, animal_id: str) -> list[Row]:
        """The groups around an animal, from the largest to the smallest."""
        return self._read(
            """
            MATCH path = (n:Entity {id: $id})-[:IN_GROUP*0..60]->(top:Animal)
            WHERE NOT (top)-[:IN_GROUP]->()
            UNWIND nodes(path)[1..] AS g
            WITH g ORDER BY g.depth
            RETURN g.id AS id, g.name AS name, g.scientific AS scientific, g.rank AS rank,
                coalesce(g.species, 0) AS species, g.depth AS depth
            """,
            id=animal_id,
        )

    # --- Lists ------------------------------------------------------------------------

    def members(
        self,
        group: Row,
        show: Show,
        status: str | None = None,
        place: str | None = None,
        extinct: bool | None = None,
        text: str | None = None,
        offset: int = 0,
        limit: int = 50,
        hidden: Sequence[Hidden] = (),
    ) -> tuple[int, list[Row]]:
        """One page of everything inside a group, and how many there are in total."""
        values = {
            **self._filters(group, status, place, extinct, text, hidden),
            "offset": offset,
            "limit": limit,
            "level": self.level(group) if show == "groups" else None,
        }
        plain = show == "species" and not (status or place or text or hidden)
        if plain and extinct is False and group.get("species", 0) > BIG and offset < 1000:
            rows = self._read(BEST_KNOWN + INSIDE + BEST_KNOWN_ORDER + SHORT, **values)
            return int(group["species"]), rows
        start = MATCH["level" if values["level"] else show]
        counted = self._read(start + INSIDE + " RETURN count(a) AS total", **values)
        rows = self._read(
            start + INSIDE + " WITH a" + ORDER[show] + " SKIP $offset LIMIT $limit" + SHORT,
            **values,
        )
        return int(counted[0]["total"]), rows

    def level(self, group: Row) -> str | None:
        """The rank to show as "types", or None to show the direct parts."""
        direct = self._read(
            DIRECT
            + "WITH sub WHERE sub.species > 0 OR sub.rank = 'species' RETURN count(sub) AS n",
            id=group["id"],
        )[0]["n"]
        if direct >= FEW or not group.get("species"):
            return None
        for rank in LEVELS:
            found = self._read(
                MATCH["level"] + INSIDE + " RETURN count(a) AS n",
                level=rank,
                **self._filters(group, None, None, None, None, ()),
            )[0]["n"]
            if found >= FEW:
                return rank
        return None

    def counts(
        self,
        group: Row,
        by: CountBy,
        status: str | None = None,
        place: str | None = None,
        extinct: bool | None = None,
        limit: int = 30,
        hidden: Sequence[Hidden] = (),
    ) -> tuple[int, list[Row]]:
        """How many species fall into each status, place or direct part of a group."""
        rank = by if by in LEVELS else self.level(group) if by == "group" else None
        values = {
            **self._filters(group, status, place, extinct, None, hidden),
            "limit": limit,
            "level": rank,
        }
        total = self._read(MATCH["species"] + INSIDE + " RETURN count(a) AS total", **values)
        return int(total[0]["total"]), self._read(COUNT_BY["level" if rank else by], **values)

    def _filters(
        self,
        group: Row,
        status: str | None,
        place: str | None,
        extinct: bool | None,
        text: str | None,
        hidden: Sequence[Hidden],
    ) -> Row:
        row = group
        wanted = THREATENED if status == "threatened" else [status] if status else None
        return {
            "id": row["id"],
            "parts": [{"first": part.enter, "last": part.leave} for part in spans(row)],
            "status": wanted,
            "place": self._places(place) if place else None,
            "extinct": extinct,
            "text": text.casefold().strip() if text else None,
            "hidden": [vars(item) for item in hidden],
        }

    @staticmethod
    def _places(name: str) -> list[str]:
        key = re.sub(r"^the\s+", "", name.casefold().strip())
        same = {"usa": "united states", "us": "united states", "america": "united states",
                "uk": "united kingdom", "britain": "united kingdom"}  # fmt: skip
        key = same.get(key, key)
        return [key, f"the {key}"]

    # --- Relationships ----------------------------------------------------------------

    def common_group(self, first: str, second: str) -> tuple[Row | None, list[Row], list[Row]]:
        """The smallest group that holds both animals, and the way from it to each of them."""
        chains = []
        for animal_id in (first, second):
            own = self._read("MATCH (a:Entity {id: $id}) WITH a, a.depth AS depth" + SHORT
                             + ", depth", id=animal_id)  # fmt: skip
            chains.append(self.lineage(animal_id) + own)
        shared = {row["id"] for row in chains[0]} & {row["id"] for row in chains[1]}
        common = max(
            (row for row in chains[0] if row["id"] in shared),
            key=lambda row: row["depth"],
            default=None,
        )
        ways = [
            [row for row in chain if common is not None and row["depth"] >= common["depth"]]
            for chain in chains
        ]
        return common, ways[0], ways[1]


COUNT_BY: dict[str, LiteralString] = {
    "status": MATCH["species"]
    + INSIDE
    + """
        AND a.status IS NOT NULL
        RETURN null AS id, a.status AS name, count(a) AS count ORDER BY count DESC LIMIT $limit
    """,
    "place": MATCH["species"]
    + INSIDE
    + """
        MATCH (a)-[:LIVES_IN]->(p:Place)
        RETURN null AS id, p.name AS name, count(DISTINCT a) AS count
        ORDER BY count DESC, name LIMIT $limit
    """,
    "level": "UNWIND $parts AS whole MATCH (sub:Animal {rank: $level})"
    " WHERE sub.enter > whole.first AND sub.enter <= whole.last"
    " WITH sub, {first: sub.enter - 0.5, last: sub.leave} AS part MATCH (a:Species)"
    + INSIDE
    + """
        RETURN sub.id AS id, sub.name AS name, count(a) AS count
        ORDER BY count DESC, name LIMIT $limit
    """,
    "group": DIRECT
    + "WITH sub, {first: sub.enter - 0.5, last: sub.leave} AS part MATCH (a:Species)"
    + INSIDE
    + """
        RETURN sub.id AS id, sub.name AS name, count(a) AS count
        ORDER BY count DESC, name LIMIT $limit
    """,
}
