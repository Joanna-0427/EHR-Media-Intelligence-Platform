"""Semantic search over indexed clinical records and summaries."""

import hashlib
from typing import Protocol

from pydantic import BaseModel

from backend.ingestion.models import ClinicalRecord
from backend.search.index import ChromaIndex

MAX_RESULTS = 5


class SearchRequest(BaseModel):
    query: str
    resource_type: str | None = None
    date_from: str | None = None
    date_to: str | None = None


class SearchHit(BaseModel):
    record_id: str
    patient_id: str
    mrn: str | None = None
    patient_name: str
    record_date: str
    resource_type: str
    summary_snippet: str
    score: float


class IndexedRecordStore(Protocol):
    def get_indexed_hash(self, record_id: str) -> str | None: ...

    def set_indexed_hash(self, record_id: str, content_hash: str) -> None: ...

    def delete_indexed(self, record_id: str) -> None: ...


def search(
    req: SearchRequest, index: ChromaIndex, max_results: int = MAX_RESULTS
) -> list[SearchHit]:
    if not req.query or not req.query.strip():
        raise ValueError("query must not be empty")

    where = {"resource_type": req.resource_type} if req.resource_type else None
    needs_date_filter = bool(req.date_from or req.date_to)
    if needs_date_filter:
        # Dates are filtered after vector search, so fetch the full applicable
        # collection (or resource_type subset) before taking top-k.
        fetch_n = index.count(where=where)
        if fetch_n == 0:
            return []
    else:
        fetch_n = max_results

    raw = index.query(req.query, n=fetch_n, where=where)
    hits = _to_hits(raw)

    if req.date_from:
        hits = [h for h in hits if h.record_date >= req.date_from]
    if req.date_to:
        hits = [h for h in hits if h.record_date <= req.date_to]

    return hits[:max_results]


def _to_hits(raw: dict) -> list[SearchHit]:
    ids = (raw.get("ids") or [[]])[0]
    metadatas = (raw.get("metadatas") or [[]])[0]
    distances = (raw.get("distances") or [[]])[0]

    hits: list[SearchHit] = []
    for record_id, metadata, distance in zip(ids, metadatas, distances):
        metadata = metadata or {}
        hits.append(
            SearchHit(
                record_id=str(metadata.get("record_id", record_id)),
                patient_id=str(metadata.get("patient_id", "")),
                mrn=metadata.get("mrn") or None,
                patient_name=str(metadata.get("patient_name", "")),
                record_date=str(metadata.get("record_date", "")),
                resource_type=str(metadata.get("resource_type", "")),
                summary_snippet=str(metadata.get("summary_snippet", "")),
                score=1.0 - float(distance),
            )
        )
    return hits


def _content_fingerprint(*parts: str) -> str:
    blob = "\x1f".join(parts)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def retract_invalid_patient_embeddings(
    store: IndexedRecordStore,
    index: ChromaIndex,
    valid_patient_ids: set[str],
) -> int:
    """Remove indexed records and summaries for patients no longer valid."""
    if valid_patient_ids:
        stale_ids = index.get_ids(
            where={"patient_id": {"$nin": sorted(valid_patient_ids)}}
        )
    else:
        stale_ids = index.get_ids()

    if stale_ids:
        index.delete(stale_ids)
        for record_id in stale_ids:
            store.delete_indexed(record_id)
    return len(stale_ids)


def sync_embeddings(
    store: IndexedRecordStore,
    index: ChromaIndex,
    patient_id: str,
    patient_name: str,
    mrn: str | None,
    records: list[ClinicalRecord],
    summary_snippet: str,
) -> dict[str, int]:
    """Re-index a patient's records + summary, replacing stale embeddings.

    Deletes embeddings for record_ids that disappeared or whose indexed
    payload changed (date, resource_kind, title, text, patient identity),
    then upserts current content. Also maintains a single summary document
    per patient at id ``summary:{patient_id}``.
    """
    current_ids = {record.record_id for record in records}
    summary_id = f"summary:{patient_id}"

    existing_ids = set(index.get_ids(where={"patient_id": patient_id}))
    stale_ids = {
        rid for rid in existing_ids if rid != summary_id and rid not in current_ids
    }
    for record_id in stale_ids:
        store.delete_indexed(record_id)
        index.delete([record_id])

    deleted = len(stale_ids)
    upserted = 0

    for record in records:
        content_hash = _content_fingerprint(
            record.date,
            record.resource_kind,
            record.title,
            record.text,
            patient_name,
            mrn or "",
            patient_id,
        )
        previous_hash = store.get_indexed_hash(record.record_id)
        if previous_hash == content_hash:
            continue

        try:
            if previous_hash is not None:
                index.delete([record.record_id])
            index.upsert(
                ids=[record.record_id],
                documents=[f"{record.title}\n{record.text}"],
                metadatas=[
                    {
                        "patient_id": patient_id,
                        "mrn": mrn or "",
                        "patient_name": patient_name,
                        "record_date": record.date,
                        "resource_type": record.resource_kind,
                        "record_id": record.record_id,
                        "summary_snippet": (record.text or record.title)[:280],
                    }
                ],
            )
        except Exception:
            raise
        else:
            store.set_indexed_hash(record.record_id, content_hash)
            upserted += 1
            if previous_hash is not None:
                deleted += 1

    latest_date = max((record.date for record in records), default="")
    summary_hash = _content_fingerprint(
        summary_snippet,
        patient_name,
        mrn or "",
        patient_id,
        latest_date,
    )
    previous_summary_hash = store.get_indexed_hash(summary_id)
    if previous_summary_hash != summary_hash:
        try:
            if previous_summary_hash is not None:
                index.delete([summary_id])
            index.upsert(
                ids=[summary_id],
                documents=[summary_snippet],
                metadatas=[
                    {
                        "patient_id": patient_id,
                        "mrn": mrn or "",
                        "patient_name": patient_name,
                        "record_date": latest_date,
                        "resource_type": "summary",
                        "record_id": summary_id,
                        "summary_snippet": summary_snippet[:280],
                    }
                ],
            )
        except Exception:
            raise
        else:
            store.set_indexed_hash(summary_id, summary_hash)
            upserted += 1
            if previous_summary_hash is not None:
                deleted += 1

    return {"upserted": upserted, "deleted": deleted}
