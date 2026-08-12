import hashlib

from dateutil.parser import ParserError, parse

from backend.ingestion.models import AuditEntry, ClinicalRecord, PatientDemographics


def normalize_date(value: str) -> str | None:
    try:
        return parse(value).date().isoformat()
    except (ParserError, TypeError, ValueError, OverflowError):
        return None


def normalize_gender(value: str | None) -> str:
    if value is None:
        return "unknown"
    return {
        "m": "male",
        "male": "male",
        "f": "female",
        "female": "female",
        "other": "other",
        "unk": "unknown",
        "unknown": "unknown",
    }.get(value.strip().lower(), "unknown")


def normalize_mrn(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.replace(" ", "").replace("-", "").upper()
    return normalized or None


def text_hash(title: str, text: str) -> str:
    return hashlib.sha256(f"{title}|{text}".encode("utf-8")).hexdigest()


def deduplicate_records(
    records: list[ClinicalRecord],
) -> tuple[list[ClinicalRecord], list[AuditEntry]]:
    kept: list[ClinicalRecord] = []
    audits: list[AuditEntry] = []
    seen: dict[tuple[str, str, str], ClinicalRecord] = {}

    for record in records:
        key = (
            record.mrn or record.patient_id,
            record.date,
            text_hash(record.title, record.text),
        )
        survivor = seen.get(key)
        if survivor is None:
            seen[key] = record
            kept.append(record)
            continue
        audits.append(
            AuditEntry(
                record_id=record.record_id,
                field="record_id",
                old_value=record.record_id,
                new_value=survivor.record_id,
                reason="duplicate_record",
            )
        )

    return kept, audits


def resolve_patient_id_conflicts(
    patients: list[PatientDemographics],
) -> tuple[list[PatientDemographics], list[AuditEntry]]:
    grouped: dict[tuple[str, str], list[PatientDemographics]] = {}
    for patient in patients:
        key = (patient.name.strip().lower(), patient.dob)
        grouped.setdefault(key, []).append(patient)

    resolved: list[PatientDemographics] = []
    audits: list[AuditEntry] = []
    for group in grouped.values():
        survivor = next((patient for patient in group if patient.mrn), group[0])
        resolved.append(survivor)
        for patient in group:
            if patient.patient_id == survivor.patient_id:
                continue
            audits.append(
                AuditEntry(
                    record_id=patient.patient_id,
                    field="patient_id",
                    old_value=patient.patient_id,
                    new_value=survivor.patient_id,
                    reason="patient_id_conflict",
                )
            )

    return resolved, audits
