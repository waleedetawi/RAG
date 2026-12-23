"""Hybrid passage search in Qdrant.

Qdrant links similar vectors into an HNSW graph and walks it, so a search scores a small part
of the index. Compressed vectors stay in memory and full vectors stay on disk.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from fastembed import SparseTextEmbedding
from numpy.typing import NDArray
from qdrant_client import QdrantClient, models

from faunagraph.graph.store import Hidden
from faunagraph.vectors.embedder import DIMENSIONS, Embedder

PASSAGES = "animals"
NAMESPACE = uuid.UUID("6f3b1f0e-7f3a-4f57-9a53-1d3b1a0f6a10")


@dataclass(frozen=True)
class Hit:
    passage_id: str
    animal_id: str
    title: str
    section: str
    text: str
    url: str
    revision: int
    enter: float
    score: float


# How much of the vector graph to walk. The usual 128 found only 90% of the true top 10 at
# 2 million passages; 512 finds about 97% and is still several times faster than a full scan.
EF = 512


def _search_params(exact: bool = False, ef: int = EF) -> models.SearchParams:
    return models.SearchParams(
        exact=exact,
        hnsw_ef=ef,
        quantization=models.QuantizationSearchParams(ignore=exact, rescore=True, oversampling=2.0),
    )


def point_id(passage_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, passage_id))


def inside(group: Hidden) -> models.Filter:
    """An animal and everything in its group. The tree numbers a group as one range."""
    return models.Filter(
        should=[
            models.FieldCondition(key="animal_id", match=models.MatchValue(value=group.id)),
            models.FieldCondition(key="enter", range=models.Range(gt=group.enter, lte=group.leave)),
        ]
    )


def create_collection(client: QdrantClient, name: str) -> None:
    if client.collection_exists(name):
        return
    client.create_collection(
        name,
        vectors_config={
            "dense": models.VectorParams(
                size=DIMENSIONS,
                distance=models.Distance.COSINE,
                datatype=models.Datatype.FLOAT16,
                on_disk=True,
            )
        },
        sparse_vectors_config={
            "bm25": models.SparseVectorParams(
                modifier=models.Modifier.IDF, index=models.SparseIndexParams(on_disk=True)
            )
        },
        hnsw_config=models.HnswConfigDiff(m=16, ef_construct=128),
        quantization_config=models.ScalarQuantization(
            scalar=models.ScalarQuantizationConfig(
                type=models.ScalarType.INT8, quantile=0.99, always_ram=True
            )
        ),
        on_disk_payload=True,
    )
    client.create_payload_index(name, "animal_id", models.PayloadSchemaType.KEYWORD)
    client.create_payload_index(name, "enter", models.PayloadSchemaType.FLOAT)


class PassageStore:
    def __init__(self, client: QdrantClient, embedder: Embedder, name: str = PASSAGES) -> None:
        self._client = client
        self._embedder = embedder
        self._bm25 = SparseTextEmbedding("Qdrant/bm25")
        self.name = name

    def count(self) -> int:
        if not self._client.collection_exists(self.name):
            return 0
        return self._client.count(self.name).count

    def add(self, rows: Sequence[dict[str, Any]], vectors: NDArray[np.float32]) -> None:
        """Safe to repeat: the same passage always gets the same ID."""
        texts = [f"{row['title']} {row['section']} {row['text']}" for row in rows]
        sparse = self._bm25.embed(texts, batch_size=256)
        points = [
            models.PointStruct(
                id=point_id(row["passage_id"]),
                vector={
                    "dense": vector.tolist(),
                    "bm25": models.SparseVector(
                        indices=words.indices.tolist(), values=words.values.tolist()
                    ),
                },
                payload=row,
            )
            for row, vector, words in zip(rows, vectors, sparse, strict=True)
        ]
        for start in range(0, len(points), 256):
            self._client.upsert(self.name, points[start : start + 256], wait=True)

    def embed_query(self, text: str) -> list[float]:
        vector: list[float] = self._embedder.embed_query(text).tolist()
        return vector

    def move(self, places: Sequence[tuple[list[str], str, float]]) -> None:
        """Update which animal some passages belong to and where it is in the tree."""
        operations = [
            models.SetPayloadOperation(
                set_payload=models.SetPayload(
                    payload={"animal_id": animal_id, "enter": enter},
                    points=[point_id(passage) for passage in passages],
                )
            )
            for passages, animal_id, enter in places
        ]
        for start in range(0, len(operations), 500):
            self._client.batch_update_points(self.name, operations[start : start + 500], wait=True)

    def record(self, passage_id: str) -> dict[str, Any] | None:
        """One stored record exactly as it is in the database, with the start of its vector."""
        found = self._client.retrieve(
            self.name, [point_id(passage_id)], with_payload=True, with_vectors=["dense"]
        )
        if not found:
            return None
        vector: Any = found[0].vector or {}
        numbers = [round(float(value), 4) for value in vector.get("dense", [])]
        return {
            "record_id": str(found[0].id),
            "collection": self.name,
            "dimensions": len(numbers),
            "vector_start": numbers[:8],
            **(found[0].payload or {}),
        }

    def remove(self, passage_id: str) -> None:
        self._client.delete(
            self.name, models.PointIdsList(points=[point_id(passage_id)]), wait=True
        )

    def which_exist(self, animal_ids: Sequence[str]) -> set[str]:
        """The animals that have at least one searchable passage."""
        found = self._client.query_points_groups(
            self.name,
            group_by="animal_id",
            limit=len(animal_ids),
            group_size=1,
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="animal_id", match=models.MatchAny(any=list(animal_ids))
                    )
                ]
            ),
            with_payload=False,
        )
        return {str(group.id) for group in found.groups}

    def search(
        self,
        text: str,
        limit: int = 30,
        within: Sequence[Hidden] = (),
        hidden: Sequence[Hidden] = (),
        using: Sequence[str] = ("dense", "bm25"),
    ) -> list[Hit]:
        """Merge meaning-based and keyword search, optionally only `within` some groups."""
        only = models.Filter(
            should=[inside(group) for group in within] or None,
            must_not=[inside(group) for group in hidden] or None,
        )
        prefetch = []
        if "dense" in using:
            query: Any = self.embed_query(text)
            prefetch.append(
                models.Prefetch(
                    query=query,
                    using="dense",
                    limit=limit * 2,
                    filter=only,
                    params=_search_params(),
                )
            )
        if "bm25" in using:
            words = next(iter(self._bm25.query_embed(text)))
            query = models.SparseVector(
                indices=words.indices.tolist(), values=words.values.tolist()
            )
            prefetch.append(
                models.Prefetch(query=query, using="bm25", limit=limit * 2, filter=only)
            )
        found = self._client.query_points(
            self.name,
            prefetch=prefetch,
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
        )
        return [_hit(point) for point in found.points]

    def search_dense(
        self, vector: Sequence[float], limit: int = 10, exact: bool = False, ef: int = EF
    ) -> list[Hit]:
        """Meaning-based search only. `exact` scores every vector, for comparison."""
        found = self._client.query_points(
            self.name,
            query=list(vector),
            using="dense",
            limit=limit,
            search_params=_search_params(exact, ef),
        )
        return [_hit(point) for point in found.points]


def _hit(point: models.ScoredPoint) -> Hit:
    payload = point.payload or {}
    keys = ("passage_id", "animal_id", "title", "section", "text", "url", "revision", "enter")
    return Hit(**{key: payload[key] for key in keys}, score=point.score)
