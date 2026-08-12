"""Lazy-loaded sentence embedding model wrapper."""

from typing import Sequence


class EmbeddingModel:
    """Wraps a SentenceTransformer model, loading weights only on first use."""

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        model = self._load()
        embeddings = model.encode(list(texts), convert_to_numpy=True)
        return embeddings.tolist()
