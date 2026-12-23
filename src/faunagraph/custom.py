"""Animals the user adds, to prove that answers come from this database.

Nobody has written about an invented animal, so a right answer about one can only come from here.
"""

import secrets
import threading
from typing import Any

from neo4j import Driver

from faunagraph.graph.store import GraphStore, Row
from faunagraph.vectors.embedder import Embedder
from faunagraph.vectors.index import embedding_text
from faunagraph.vectors.store import PassageStore

LIMIT = 20


class CustomAnimalError(ValueError):
    """The animal could not be added. The message is safe to show."""


class CustomAnimals:
    def __init__(
        self, driver: Driver, graph: GraphStore, passages: PassageStore, embedder: Embedder
    ) -> None:
        self._driver = driver
        self._graph = graph
        self._passages = passages
        self._embedder = embedder
        self._lock = threading.Lock()

    def all(self) -> list[Row]:
        with self._driver.session() as session:
            return session.run(
                "MATCH (n:Animal:Custom)-[:IN_GROUP]->(g:Animal)"
                " RETURN n.id AS id, n.name AS name, g.name AS group ORDER BY n.name"
            ).data()

    def add(self, name: str, group: str, description: str) -> dict[str, Any]:
        with self._lock:
            if len(self.all()) >= LIMIT:
                raise CustomAnimalError(f"You can add up to {LIMIT} animals. Remove one first.")
            if self._graph.find(name) and any(
                found.name.casefold() == name.casefold() for found in self._graph.find(name)
            ):
                raise CustomAnimalError(f"The database already has an animal called {name}.")
            parents = self._graph.find(group)
            if not parents:
                raise CustomAnimalError(f"The database has no group called {group}.")
            parent = parents[0]
            if parent.leave <= parent.enter:
                raise CustomAnimalError(f"{parent.name} is a single animal. Choose a group.")
            animal_id = f"custom-{secrets.token_hex(6)}"
            # Halfway between two numbers of the tree: inside the group, but nobody else's place.
            place = parent.enter + 0.5
            row = {
                "passage_id": f"{animal_id}-0",
                "animal_id": animal_id,
                "title": name,
                "section": "Description",
                "text": description,
                "url": "",
                "revision": 0,
                "enter": place,
            }
            self._passages.add([row], self._embedder.embed([embedding_text(row)]))
            with self._driver.session() as session:
                session.run(
                    "MATCH (g:Entity {id: $group})"
                    " CREATE (n:Entity:Animal:Custom {id: $id, name: $name, rank: 'animal',"
                    " source: 'You', enter: $place, leave: $place, depth: g.depth + 1,"
                    " species: 0, popularity: 0, has_article: true})-[:IN_GROUP]->(g)",
                    group=parent.id,
                    id=animal_id,
                    name=name,
                    place=place,
                ).consume()
                session.run("CALL db.index.fulltext.awaitEventuallyConsistentIndexRefresh()")
            return {"id": animal_id, "name": name, "group": parent.name, "record": f"{animal_id}-0"}

    def remove(self, animal_id: str) -> bool:
        with self._lock, self._driver.session() as session:
            result = session.run(
                "MATCH (n:Animal:Custom {id: $id}) DETACH DELETE n", id=animal_id
            ).consume()
            if not result.counters.nodes_deleted:
                return False
            self._passages.remove(f"{animal_id}-0")
            return True
