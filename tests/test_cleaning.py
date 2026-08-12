from backend.ingestion.cleaners import (
    normalize_date,
    deduplicate_records,
    resolve_patient_id_conflicts,
)
from backend.ingestion.models import ClinicalRecord, PatientDemographics


def test_normalize_date_multiple_formats():
    assert normalize_date("03/15/2024") == "2024-03-15"
    assert normalize_date("2024-03-15") == "2024-03-15"
    assert normalize_date("Mar 15 2024") == "2024-03-15"
    assert normalize_date("not-a-date") is None


def test_deduplicate_keeps_different_dates_same_text():
    a = ClinicalRecord(
        record_id="r1", patient_id="p1", resource_kind="document",
        date="2024-01-01", title="Note", text="Chest pain",
    )
    b = ClinicalRecord(
        record_id="r2", patient_id="p1", resource_kind="document",
        date="2024-06-01", title="Note", text="Chest pain",
    )
    c = ClinicalRecord(
        record_id="r3", patient_id="p1", resource_kind="document",
        date="2024-01-01", title="Note", text="Chest pain",
    )
    kept, audits = deduplicate_records([a, b, c])
    ids = {r.record_id for r in kept}
    assert ids == {"r1", "r2"}
    assert any(a.reason == "duplicate_record" for a in audits)


def test_deduplicate_prefers_mrn_over_patient_id():
    a = ClinicalRecord(
        record_id="r1", patient_id="p1", mrn="MRN001",
        resource_kind="document", date="2024-01-01",
        title="Note", text="Chest pain",
    )
    b = ClinicalRecord(
        record_id="r2", patient_id="p2", mrn="MRN001",
        resource_kind="document", date="2024-01-01",
        title="Note", text="Chest pain",
    )

    kept, audits = deduplicate_records([a, b])

    assert [record.record_id for record in kept] == ["r1"]
    assert [audit.record_id for audit in audits] == ["r2"]


def test_resolve_conflicting_mrns_same_name_dob():
    p1 = PatientDemographics(
        patient_id="id-a", mrn="MRN001", name="Jane Doe",
        dob="1990-01-01", gender="female",
    )
    p2 = PatientDemographics(
        patient_id="id-b", mrn="", name="Jane Doe",
        dob="1990-01-01", gender="F",
    )
    patients, audits = resolve_patient_id_conflicts([p1, p2])
    assert len(patients) == 1
    assert patients[0].mrn == "MRN001"
    assert any("conflict" in a.reason for a in audits)
