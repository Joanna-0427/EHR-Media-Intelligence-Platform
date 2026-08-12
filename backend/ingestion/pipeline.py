import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend.db.store import SQLiteStore
from backend.ingestion.cleaners import (
    deduplicate_records,
    normalize_date,
    normalize_gender,
    normalize_mrn,
    resolve_patient_id_conflicts,
)
from backend.ingestion.loaders import load_csv, load_json, map_resource_kind
from backend.ingestion.models import (
    AuditEntry,
    CleaningResult,
    ClinicalRecord,
    PatientDemographics,
)


def _quarantine(
    store: SQLiteStore, reason: str, source_format: str, row: dict[str, Any]
) -> None:
    store.add_quarantine(
        reason=reason,
        source_format=source_format,
        raw_payload=json.dumps(row, sort_keys=True),
    )


def _clean_patient(
    row: dict[str, Any], source_format: str, store: SQLiteStore
) -> PatientDemographics | None:
    mrn = normalize_mrn(row.get("mrn"))
    patient_id = str(row.get("patient_id") or "").strip() or mrn
    if not patient_id:
        _quarantine(store, "missing_patient_identifier", source_format, row)
        return None

    dob = normalize_date(str(row.get("dob") or ""))
    if dob is None:
        _quarantine(store, "unparseable_patient_dob", source_format, row)
        return None

    try:
        return PatientDemographics(
            patient_id=patient_id,
            mrn=mrn,
            name=str(row.get("name") or "").strip(),
            dob=dob,
            gender=normalize_gender(row.get("gender")),
        )
    except ValidationError:
        _quarantine(store, "invalid_patient", source_format, row)
        return None


def _clean_record(
    row: dict[str, Any], source_format: str, store: SQLiteStore
) -> ClinicalRecord | None:
    mrn = normalize_mrn(row.get("mrn"))
    patient_id = str(row.get("patient_id") or "").strip() or mrn
    if not patient_id:
        _quarantine(store, "missing_patient_identifier", source_format, row)
        return None

    date = normalize_date(str(row.get("date") or ""))
    if date is None:
        _quarantine(store, "unparseable_record_date", source_format, row)
        return None

    title = str(row.get("title") or "").strip()
    text = str(row.get("text") or "").strip()
    if not title and not text:
        _quarantine(store, "empty_clinical_record", source_format, row)
        return None

    try:
        return ClinicalRecord(
            record_id=str(row.get("record_id") or "").strip(),
            patient_id=patient_id,
            mrn=mrn,
            resource_kind=map_resource_kind(row.get("type")),
            date=date,
            title=title,
            text=text,
        )
    except ValidationError:
        _quarantine(store, "invalid_clinical_record", source_format, row)
        return None


def run_ingestion(
    json_path: Path, csv_path: Path, store: SQLiteStore
) -> CleaningResult:
    json_patients, json_records = load_json(json_path)
    csv_patients, csv_records = load_csv(csv_path)

    patients = [
        patient
        for row, source_format in [
            *((row, "json") for row in json_patients),
            *((row, "csv") for row in csv_patients),
        ]
        if (patient := _clean_patient(row, source_format, store)) is not None
    ]
    records = [
        record
        for row, source_format in [
            *((row, "json") for row in json_records),
            *((row, "csv") for row in csv_records),
        ]
        if (record := _clean_record(row, source_format, store)) is not None
    ]

    resolved_patients, conflict_audits = resolve_patient_id_conflicts(patients)
    patient_id_map = {
        audit.old_value: audit.new_value
        for audit in conflict_audits
        if audit.old_value and audit.new_value
    }
    patient_mrn_map = {
        patient.patient_id: patient.mrn
        for patient in resolved_patients
        if patient.mrn
    }
    remapped_records: list[ClinicalRecord] = []
    for record in records:
        patient_id = patient_id_map.get(record.patient_id, record.patient_id)
        remapped_records.append(
            record.model_copy(
                update={
                    "patient_id": patient_id,
                    "mrn": patient_mrn_map.get(patient_id) or record.mrn,
                }
            )
        )
    deduplicated_records, duplicate_audits = deduplicate_records(remapped_records)
    audits: list[AuditEntry] = conflict_audits + duplicate_audits

    for audit in audits:
        store.add_audit(audit.model_dump())

    return CleaningResult(
        patients=resolved_patients,
        records=deduplicated_records,
        audits=audits,
    )
