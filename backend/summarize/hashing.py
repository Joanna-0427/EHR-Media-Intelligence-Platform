import hashlib

from backend.ingestion.models import ClinicalRecord


def patient_content_hash(records: list[ClinicalRecord]) -> str:
    """Fingerprint clinical content independently of input order."""
    parts = sorted(
        (record.date, record.resource_kind, record.title, record.text)
        for record in records
    )
    blob = "\n".join("|".join(part) for part in parts)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
