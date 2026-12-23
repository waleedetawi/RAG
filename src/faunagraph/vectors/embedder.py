"""Local models. No text leaves this computer."""

from collections.abc import Sequence
from functools import cached_property

import numpy as np
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from numpy.typing import NDArray

DIMENSIONS = 384
# The model card recommends this prefix for short questions, and none for passages.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
RERANKER = "Xenova/ms-marco-MiniLM-L-6-v2"


class Embedder:
    def __init__(self, model_name: str, threads: int | None = None) -> None:
        self._name = model_name
        self._threads = threads

    @cached_property
    def _model(self) -> TextEmbedding:
        return TextEmbedding(self._name, threads=self._threads)

    def embed(self, texts: Sequence[str], batch_size: int = 32) -> NDArray[np.float32]:
        """Similar lengths are batched together, which avoids computing on padding."""
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        vectors = np.zeros((len(texts), DIMENSIONS), dtype=np.float32)
        embedded = self._model.embed([texts[i] for i in order], batch_size=batch_size)
        for index, vector in zip(order, embedded, strict=True):
            vectors[index] = vector
        return vectors

    def embed_query(self, text: str) -> NDArray[np.float32]:
        vector: NDArray[np.float32] = self.embed([QUERY_PREFIX + text])[0]
        return vector


class Reranker:
    """Reads the question and a passage together, which is slower but more precise."""

    @cached_property
    def _model(self) -> TextCrossEncoder:
        return TextCrossEncoder(RERANKER)

    def score(self, question: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        return [float(score) for score in self._model.rerank(question, list(texts), batch_size=16)]
