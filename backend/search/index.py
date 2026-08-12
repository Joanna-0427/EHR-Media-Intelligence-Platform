"""ChromaDB-backed vector index for clinical records and summaries."""

from pathlib import Path
from typing import Any

import chromadb

from backend.search.embeddings import EmbeddingModel

COLLECTION_NAME = "clinical_records"


class ChromaIndex:
    """Persistent Chroma collection with a lazily-loaded embedding model.

    Similarity scores are reported as ``1 - cosine_distance`` (the collection
    uses ``hnsw:space = cosine``), so a score of 1.0 is an exact match and 0.0
    is orthogonal/unrelated.
    """

    def __init__(
        self,
        persist_dir: Path,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
        collection_name: str = COLLECTION_NAME,
    ) -> None:
        self.persist_dir = Path(persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self._embedder = EmbeddingModel(model_name)
        self._client = chromadb.PersistentClient(path=str(self.persist_dir))
        self._collection = self._client.get_or_create_collection(
            collection_name, metadata={"hnsw:space": "cosine"}
        )

    def upsert(
        self,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        if not ids:
            return
        embeddings = self._embedder.encode(documents)
        self._collection.upsert(
            ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas
        )

    def delete(self, ids: list[str]) -> None:
        if not ids:
            return
        self._collection.delete(ids=ids)

    def query(
        self,
        text: str,
        n: int = 5,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        embedding = self._embedder.encode([text])[0]
        kwargs: dict[str, Any] = {
            "query_embeddings": [embedding],
            "n_results": n,
            "include": ["metadatas", "documents", "distances"],
        }
        if where:
            kwargs["where"] = where
        return self._collection.query(**kwargs)

    def get_ids(self, where: dict[str, Any] | None = None) -> list[str]:
        result = self._collection.get(where=where, include=[])
        return list(result.get("ids") or [])

    def count(self, where: dict[str, Any] | None = None) -> int:
        if where:
            return len(self.get_ids(where=where))
        return self._collection.count()
