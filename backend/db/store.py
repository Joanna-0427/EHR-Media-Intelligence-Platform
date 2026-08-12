import sqlite3
from pathlib import Path

from backend.db.schema import SCHEMA_SQL


class SQLiteStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def add_quarantine(
        self, *, reason: str, source_format: str, raw_payload: str
    ) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO quarantine (reason, source_format, raw_payload)
                VALUES (?, ?, ?)
                """,
                (reason, source_format, raw_payload),
            )
            return int(cursor.lastrowid)

    def add_audit(self, entry: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_log (record_id, field, old_value, new_value, reason)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    entry["record_id"],
                    entry["field"],
                    entry.get("old_value"),
                    entry.get("new_value"),
                    entry["reason"],
                ),
            )

    def upsert_bundle(
        self,
        patient_id: str,
        bundle_json: str,
        valid: bool,
        validation_errors: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO fhir_bundles (patient_id, bundle_json, valid, validation_errors)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(patient_id) DO UPDATE SET
                    bundle_json = excluded.bundle_json,
                    valid = excluded.valid,
                    validation_errors = excluded.validation_errors,
                    updated_at = datetime('now')
                """,
                (patient_id, bundle_json, int(valid), validation_errors),
            )

    def get_bundle(self, patient_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT patient_id, bundle_json, valid, validation_errors
                FROM fhir_bundles
                WHERE patient_id = ?
                """,
                (patient_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "patient_id": row["patient_id"],
            "bundle_json": row["bundle_json"],
            "valid": bool(row["valid"]),
            "validation_errors": row["validation_errors"],
        }

    def list_valid_patient_ids(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT patient_id
                FROM fhir_bundles
                WHERE valid = 1
                ORDER BY patient_id
                """
            ).fetchall()
        return [row["patient_id"] for row in rows]

    def get_summary(self, patient_id: str, content_hash: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT patient_id, content_hash, summary_text, confidence, disclaimer, source
                FROM summaries
                WHERE patient_id = ? AND content_hash = ?
                """,
                (patient_id, content_hash),
            ).fetchone()
        if row is None:
            return None
        return dict(row)

    def get_latest_summary(self, patient_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT patient_id, content_hash, summary_text, confidence, disclaimer, source
                FROM summaries
                WHERE patient_id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (patient_id,),
            ).fetchone()
        if row is None:
            return None
        return dict(row)

    def upsert_summary(self, row: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO summaries (
                    patient_id, content_hash, summary_text, confidence, disclaimer, source
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(patient_id, content_hash) DO UPDATE SET
                    summary_text = excluded.summary_text,
                    confidence = excluded.confidence,
                    disclaimer = excluded.disclaimer,
                    source = excluded.source,
                    created_at = datetime('now')
                """,
                (
                    row["patient_id"],
                    row["content_hash"],
                    row["summary_text"],
                    row["confidence"],
                    row["disclaimer"],
                    row["source"],
                ),
            )

    def get_indexed_hash(self, record_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT content_hash
                FROM indexed_records
                WHERE record_id = ?
                """,
                (record_id,),
            ).fetchone()
        if row is None:
            return None
        return row["content_hash"]

    def set_indexed_hash(self, record_id: str, content_hash: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO indexed_records (record_id, content_hash)
                VALUES (?, ?)
                ON CONFLICT(record_id) DO UPDATE SET
                    content_hash = excluded.content_hash
                """,
                (record_id, content_hash),
            )

    def delete_indexed(self, record_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM indexed_records WHERE record_id = ?",
                (record_id,),
            )

    def list_indexed_record_ids(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT record_id FROM indexed_records"
            ).fetchall()
        return {row["record_id"] for row in rows}
