import csv
import json
from pathlib import Path
from typing import Any


RawRow = dict[str, Any]


def load_json(path: Path) -> tuple[list[RawRow], list[RawRow]]:
    with path.open(encoding="utf-8") as source:
        payload = json.load(source)
    return list(payload.get("patients", [])), list(payload.get("records", []))


def load_csv(path: Path) -> tuple[list[RawRow], list[RawRow]]:
    patients: list[RawRow] = []
    records: list[RawRow] = []
    with path.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            patients.append(
                {
                    "patient_id": row.get("patient_id"),
                    "mrn": row.get("mrn"),
                    "name": row.get("name"),
                    "dob": row.get("dob"),
                    "gender": row.get("gender"),
                }
            )
            records.append(
                {
                    "record_id": row.get("record_id"),
                    "patient_id": row.get("patient_id"),
                    "mrn": row.get("mrn"),
                    "type": row.get("type"),
                    "date": row.get("date"),
                    "title": row.get("title"),
                    "text": row.get("text"),
                }
            )
    return patients, records


def map_resource_kind(value: str | None) -> str:
    if (value or "").strip().lower() in {"lab", "imaging"}:
        return "diagnostic_report"
    return "document"
