import pytest

from backend.db.store import SQLiteStore
from backend.ingestion.models import ClinicalRecord
from backend.search.index import ChromaIndex
from backend.search import service as search_service
from backend.search.service import SearchRequest, search, sync_embeddings


def test_search_filters_by_resource_type(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    idx.upsert(
        ids=["1", "2"],
        documents=["Elevated troponin concerning for MI", "Routine wellness visit note"],
        metadatas=[
            {"patient_id": "p1", "mrn": "M1", "patient_name": "A", "record_date": "2024-03-01",
             "resource_type": "diagnostic_report", "record_id": "r1", "summary_snippet": "cardiac"},
            {"patient_id": "p2", "mrn": "M2", "patient_name": "B", "record_date": "2024-03-01",
             "resource_type": "document", "record_id": "r2", "summary_snippet": "wellness"},
        ],
    )
    hits = search(SearchRequest(query="heart attack labs", resource_type="diagnostic_report"), idx)
    assert len(hits) <= 5
    assert all(h.resource_type == "diagnostic_report" for h in hits)


def test_search_returns_at_most_five_hits(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    ids = [str(i) for i in range(8)]
    documents = [f"Clinical note number {i} about routine care" for i in range(8)]
    metadatas = [
        {
            "patient_id": f"p{i}",
            "mrn": f"M{i}",
            "patient_name": f"Patient {i}",
            "record_date": "2024-01-01",
            "resource_type": "document",
            "record_id": f"r{i}",
            "summary_snippet": "note",
        }
        for i in range(8)
    ]
    idx.upsert(ids=ids, documents=documents, metadatas=metadatas)

    hits = search(SearchRequest(query="routine care note"), idx)

    assert len(hits) <= 5


def test_search_filters_by_date_range(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    idx.upsert(
        ids=["1", "2"],
        documents=["Chest pain evaluation", "Chest pain evaluation follow-up"],
        metadatas=[
            {"patient_id": "p1", "mrn": "M1", "patient_name": "A", "record_date": "2023-01-01",
             "resource_type": "document", "record_id": "r1", "summary_snippet": "old"},
            {"patient_id": "p1", "mrn": "M1", "patient_name": "A", "record_date": "2024-06-01",
             "resource_type": "document", "record_id": "r2", "summary_snippet": "recent"},
        ],
    )
    hits = search(
        SearchRequest(query="chest pain", date_from="2024-01-01", date_to="2024-12-31"),
        idx,
    )
    assert all(h.record_date >= "2024-01-01" for h in hits)
    assert any(h.record_id == "r2" for h in hits)
    assert all(h.record_id != "r1" for h in hits)


def test_search_date_filter_requests_full_collection_size():
    index = _FakeSearchIndex(collection_size=70, in_range_from=65)

    hits = search(SearchRequest(query="chest pain", date_from="2024-01-01"), index)

    assert index.requested_n == 70
    assert [hit.record_id for hit in hits] == ["r65", "r66", "r67", "r68", "r69"]


def test_search_date_filter_with_resource_type_uses_filtered_count():
    index = _FakeSearchIndex(collection_size=70, in_range_from=65)

    search(
        SearchRequest(
            query="chest pain",
            resource_type="diagnostic_report",
            date_from="2024-01-01",
        ),
        index,
    )

    assert index.requested_where == {"resource_type": "diagnostic_report"}
    assert index.requested_n == 12


def test_search_date_filter_fetches_beyond_fifty_for_low_ranked_in_range_doc(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    n_docs = 60
    ids = [str(i) for i in range(n_docs)]
    documents = []
    metadatas = []
    for i in range(n_docs):
        if i < 55:
            documents.append(f"Unrelated administrative paperwork form {i}")
            record_date = "2023-01-01"
        else:
            documents.append(f"Chest pain evaluation note {i}")
            record_date = "2024-06-01"
        metadatas.append(
            {
                "patient_id": f"p{i}",
                "mrn": f"M{i}",
                "patient_name": f"Patient {i}",
                "record_date": record_date,
                "resource_type": "document",
                "record_id": f"r{i}",
                "summary_snippet": "note",
            }
        )
    idx.upsert(ids=ids, documents=documents, metadatas=metadatas)

    hits = search(
        SearchRequest(query="chest pain", date_from="2024-01-01", date_to="2024-12-31"),
        idx,
    )

    assert len(hits) <= 5
    assert hits
    assert all(h.record_date >= "2024-01-01" for h in hits)
    assert any(h.record_id in {f"r{i}" for i in range(55, 60)} for h in hits)


def test_search_raises_on_empty_query(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    try:
        search(SearchRequest(query="   "), idx)
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_sync_embeddings_indexes_records_and_summary(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    records = [
        ClinicalRecord(
            record_id="r1",
            patient_id="p1",
            resource_kind="document",
            date="2024-01-01",
            title="Note",
            text="Patient reports mild headache",
        )
    ]
    sync_embeddings(
        store=_FakeIndexedStore(),
        index=idx,
        patient_id="p1",
        patient_name="Alice",
        mrn="M1",
        records=records,
        summary_snippet="Headache follow up recommended",
    )
    hits = search(SearchRequest(query="headache"), idx)
    record_ids = {h.record_id for h in hits}
    assert "r1" in record_ids
    assert "summary:p1" in record_ids


def test_sync_embeddings_removes_deleted_records(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    store = _FakeIndexedStore()
    records = [
        ClinicalRecord(
            record_id="r1",
            patient_id="p1",
            resource_kind="document",
            date="2024-01-01",
            title="Note",
            text="Patient reports mild headache",
        ),
        ClinicalRecord(
            record_id="r2",
            patient_id="p1",
            resource_kind="document",
            date="2024-02-01",
            title="Note",
            text="Patient reports back pain",
        ),
    ]
    sync_embeddings(store, idx, "p1", "Alice", "M1", records, "summary text")

    sync_embeddings(store, idx, "p1", "Alice", "M1", records[:1], "summary text")

    existing_ids = idx.get_ids(where={"patient_id": "p1"})
    assert "r2" not in existing_ids
    assert "r1" in existing_ids


def test_sync_embeddings_clears_hash_before_chroma_delete_on_removal():
    call_order: list[tuple[str, object]] = []
    store = _TrackingIndexedStore(call_order)
    store.set_indexed_hash("r2", "stale-hash")
    index = _StaleRemovalIndex(call_order)
    records = [
        ClinicalRecord(
            record_id="r1",
            patient_id="p1",
            resource_kind="document",
            date="2024-01-01",
            title="Note",
            text="Patient reports mild headache",
        )
    ]

    with pytest.raises(RuntimeError, match="delete failed"):
        sync_embeddings(store, index, "p1", "Alice", "M1", records, "summary text")

    assert call_order[0] == ("store_delete", "r2")
    assert call_order[1] == ("chroma_delete", ["r2"])
    assert store.get_indexed_hash("r2") is None


def test_sync_embeddings_reindexes_summary_when_latest_date_changes(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    store = _FakeIndexedStore()
    summary_text = "Stable patient summary text"
    record = ClinicalRecord(
        record_id="r1",
        patient_id="p1",
        resource_kind="document",
        date="2023-01-01",
        title="Note",
        text="Patient reports mild headache",
    )
    sync_embeddings(store, idx, "p1", "Alice", "M1", [record], summary_text)

    result = idx._collection.get(ids=["summary:p1"], include=["metadatas"])
    assert result["metadatas"][0]["record_date"] == "2023-01-01"

    updated = record.model_copy(update={"date": "2024-01-01"})
    sync_embeddings(store, idx, "p1", "Alice", "M1", [updated], summary_text)

    result = idx._collection.get(ids=["summary:p1"], include=["metadatas"])
    assert result["metadatas"][0]["record_date"] == "2024-01-01"


def test_sync_embeddings_reindexes_when_resource_kind_changes(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    store = _FakeIndexedStore()
    record = ClinicalRecord(
        record_id="r1",
        patient_id="p1",
        resource_kind="document",
        date="2024-01-01",
        title="Note",
        text="Patient reports mild headache",
    )
    sync_embeddings(store, idx, "p1", "Alice", "M1", [record], "summary text")

    doc_hits = search(SearchRequest(query="headache", resource_type="document"), idx)
    assert any(h.record_id == "r1" for h in doc_hits)
    report_hits = search(
        SearchRequest(query="headache", resource_type="diagnostic_report"), idx
    )
    assert all(h.record_id != "r1" for h in report_hits)

    updated = record.model_copy(update={"resource_kind": "diagnostic_report"})
    sync_embeddings(store, idx, "p1", "Alice", "M1", [updated], "summary text")

    report_hits = search(
        SearchRequest(query="headache", resource_type="diagnostic_report"), idx
    )
    assert any(
        h.record_id == "r1" and h.resource_type == "diagnostic_report"
        for h in report_hits
    )
    doc_hits = search(SearchRequest(query="headache", resource_type="document"), idx)
    assert all(h.record_id != "r1" for h in doc_hits)


def test_sync_embeddings_does_not_update_hash_when_chroma_upsert_fails():
    store = _FakeIndexedStore()
    index = _FailingUpsertIndex()
    record = ClinicalRecord(
        record_id="r1",
        patient_id="p1",
        resource_kind="document",
        date="2024-01-01",
        title="Note",
        text="Patient reports mild headache",
    )

    with pytest.raises(RuntimeError, match="upsert failed"):
        sync_embeddings(store, index, "p1", "Alice", "M1", [record], "summary")

    assert store.get_indexed_hash("r1") is None


def test_retracts_embeddings_when_patient_becomes_invalid(tmp_path, chroma_dir):
    store = SQLiteStore(tmp_path / "store.db")
    store.init_schema()
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    records = [
        ClinicalRecord(
            record_id="r1",
            patient_id="p1",
            resource_kind="document",
            date="2024-01-01",
            title="Cardiology note",
            text="Patient has a distinctive mitral valve finding",
        )
    ]
    store.upsert_bundle("p1", "{}", True, "")
    sync_embeddings(
        store, idx, "p1", "Alice", "M1", records, "Distinctive mitral valve finding"
    )
    assert idx.get_ids(where={"patient_id": "p1"}) == ["r1", "summary:p1"]

    store.upsert_bundle("p1", "{}", False, "invalid bundle")
    retract = getattr(search_service, "retract_invalid_patient_embeddings", None)
    assert retract is not None, "invalid-patient retraction helper is missing"
    retract(store, idx, set(store.list_valid_patient_ids()))

    assert idx.get_ids(where={"patient_id": "p1"}) == []
    assert store.list_indexed_record_ids() == set()
    assert all(
        hit.patient_id != "p1"
        for hit in search(SearchRequest(query="distinctive mitral valve"), idx)
    )


class _FakeIndexedStore:
    def __init__(self):
        self._hashes: dict[str, str] = {}

    def get_indexed_hash(self, record_id: str) -> str | None:
        return self._hashes.get(record_id)

    def set_indexed_hash(self, record_id: str, content_hash: str) -> None:
        self._hashes[record_id] = content_hash

    def delete_indexed(self, record_id: str) -> None:
        self._hashes.pop(record_id, None)


class _FakeSearchIndex:
    def __init__(self, collection_size: int = 70, in_range_from: int = 65):
        self.collection_size = collection_size
        self.in_range_from = in_range_from
        self.requested_n = 0
        self.requested_where = None
        self._resource_type_counts = {"diagnostic_report": 12, "document": collection_size - 12}

    def count(self, where=None) -> int:
        if where and "resource_type" in where:
            return self._resource_type_counts.get(where["resource_type"], 0)
        return self.collection_size

    def query(self, text: str, n: int = 5, where=None) -> dict:
        self.requested_n = n
        self.requested_where = where
        ids = [f"r{i}" for i in range(n)]
        metadatas = [
            {
                "patient_id": "p1",
                "mrn": "M1",
                "patient_name": "Alice",
                "record_date": "2023-01-01" if i < self.in_range_from else "2024-01-01",
                "resource_type": "document",
                "record_id": record_id,
                "summary_snippet": "note",
            }
            for i, record_id in enumerate(ids)
        ]
        return {
            "ids": [ids],
            "metadatas": [metadatas],
            "distances": [[i / 100 for i in range(n)]],
        }


class _StaleRemovalIndex:
    def __init__(self, call_order: list[tuple[str, object]]):
        self._call_order = call_order

    def get_ids(self, where=None) -> list[str]:
        return ["r1", "r2", "summary:p1"]

    def delete(self, ids: list[str]) -> None:
        self._call_order.append(("chroma_delete", ids))
        raise RuntimeError("delete failed")

    def upsert(self, ids, documents, metadatas) -> None:
        self._call_order.append(("upsert", ids))


class _TrackingIndexedStore(_FakeIndexedStore):
    def __init__(self, call_order: list[tuple[str, object]]):
        super().__init__()
        self._call_order = call_order

    def delete_indexed(self, record_id: str) -> None:
        self._call_order.append(("store_delete", record_id))
        super().delete_indexed(record_id)


class _FailingUpsertIndex:
    def get_ids(self, where=None) -> list[str]:
        return []

    def delete(self, ids: list[str]) -> None:
        pass

    def upsert(self, ids, documents, metadatas) -> None:
        raise RuntimeError("upsert failed")
