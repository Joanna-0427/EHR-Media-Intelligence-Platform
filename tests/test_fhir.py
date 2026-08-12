import json

from fhir.resources.R4B.bundle import Bundle

from backend.fhir.mapper import build_patient_bundle
from backend.fhir.pipeline import run_fhir_pipeline
from backend.fhir.validate import ValidationReport, validate_bundle
from backend.ingestion.models import (
    CleaningResult,
    ClinicalRecord,
    PatientDemographics,
)


def _patient() -> PatientDemographics:
    return PatientDemographics(
        patient_id="p1",
        mrn="MRN100",
        name="Alex Rivera",
        dob="1985-04-12",
        gender="male",
    )


def _records() -> list[ClinicalRecord]:
    return [
        ClinicalRecord(
            record_id="d1",
            patient_id="p1",
            resource_kind="document",
            date="2024-02-01",
            title="ED Note",
            text="Chief concern: dyspnea",
        ),
        ClinicalRecord(
            record_id="lab1",
            patient_id="p1",
            resource_kind="diagnostic_report",
            date="2024-02-02",
            title="CBC",
            text="WBC elevated",
        ),
    ]


def test_bundle_contains_patient_docref_and_diagnostic_report():
    bundle = build_patient_bundle(_patient(), _records())

    assert bundle.type == "collection"
    types = {entry.resource.resource_type for entry in bundle.entry}
    assert types == {"Patient", "DocumentReference", "DiagnosticReport"}
    assert "Encounter" not in types
    report = validate_bundle(bundle)
    assert report.valid is True
    assert report.errors == []


def test_mapper_preserves_clinical_fields_and_references():
    bundle = build_patient_bundle(_patient(), _records())
    resources = {entry.resource.resource_type: entry.resource for entry in bundle.entry}

    patient = resources["Patient"]
    assert patient.id == "p1"
    assert patient.identifier[0].system == "urn:oid:ehr-mrn"
    assert patient.identifier[0].value == "MRN100"
    assert patient.birthDate.isoformat() == "1985-04-12"

    document = resources["DocumentReference"]
    assert document.subject.reference == "Patient/p1"
    assert document.description == "Chief concern: dyspnea"
    assert document.type.text == "ED Note"

    report = resources["DiagnosticReport"]
    assert report.subject.reference == "Patient/p1"
    assert report.code.text == "CBC"
    assert report.conclusion == "WBC elevated"


def test_validate_bundle_rejects_collection_without_patient():
    bundle = Bundle(type="collection")

    report = validate_bundle(bundle)

    assert report.valid is False
    assert any("Patient" in error for error in report.errors)


def test_validate_bundle_rejects_patient_only_bundle():
    bundle = build_patient_bundle(_patient(), [])

    report = validate_bundle(bundle)

    assert report.valid is False
    assert any("clinical resource" in error for error in report.errors)


def test_validate_bundle_accepts_patient_with_document_only():
    bundle = build_patient_bundle(_patient(), [_records()[0]])

    report = validate_bundle(bundle)

    assert report.valid is True
    assert report.errors == []


def test_validate_bundle_accepts_patient_with_diagnostic_report_only():
    bundle = build_patient_bundle(_patient(), [_records()[1]])

    report = validate_bundle(bundle)

    assert report.valid is True
    assert report.errors == []


def test_validate_bundle_accepts_patient_with_both_clinical_resource_types():
    bundle = build_patient_bundle(_patient(), _records())

    report = validate_bundle(bundle)

    assert report.valid is True
    assert report.errors == []


def test_pipeline_persists_bundle_and_writes_report(store, tmp_path):
    report_path = tmp_path / "fhir-validation.txt"
    cleaning = CleaningResult(patients=[_patient()], records=_records())

    reports = run_fhir_pipeline(cleaning, store, report_path=report_path)

    assert reports == [ValidationReport(patient_id="p1", valid=True, errors=[])]
    persisted = store.get_bundle("p1")
    assert persisted is not None
    assert persisted["valid"] is True
    assert json.loads(persisted["bundle_json"])["type"] == "collection"
    assert store.list_valid_patient_ids() == ["p1"]
    assert "p1: valid" in report_path.read_text()


def test_pipeline_isolates_per_patient_mapping_failure(store, tmp_path, monkeypatch):
    from backend.fhir import pipeline

    other_patient = PatientDemographics(
        patient_id="p2", mrn="MRN200", name="Sam Lee", dob="1990-01-01", gender="female"
    )
    other_records = [
        ClinicalRecord(
            record_id="d2",
            patient_id="p2",
            resource_kind="document",
            date="2024-03-01",
            title="ED Note",
            text="Chief concern: chest pain",
        )
    ]

    original_build = pipeline.build_patient_bundle

    def flaky_build(patient, records):
        if patient.patient_id == "p1":
            raise ValueError("boom: malformed record")
        return original_build(patient, records)

    monkeypatch.setattr(pipeline, "build_patient_bundle", flaky_build)

    cleaning = CleaningResult(
        patients=[_patient(), other_patient],
        records=_records() + other_records,
    )

    reports = run_fhir_pipeline(cleaning, store, report_path=tmp_path / "report.txt")

    reports_by_patient = {report.patient_id: report for report in reports}
    assert reports_by_patient["p1"].valid is False
    assert "boom" in reports_by_patient["p1"].errors[0]
    assert reports_by_patient["p2"].valid is True

    persisted_p1 = store.get_bundle("p1")
    assert persisted_p1 is not None
    assert persisted_p1["valid"] is False
    persisted_p2 = store.get_bundle("p2")
    assert persisted_p2 is not None
    assert persisted_p2["valid"] is True
    assert store.list_valid_patient_ids() == ["p2"]


def test_pipeline_persists_invalid_bundle_but_excludes_from_valid_ids(
    store, tmp_path, monkeypatch
):
    from backend.fhir import pipeline

    monkeypatch.setattr(
        pipeline,
        "validate_bundle",
        lambda bundle: ValidationReport(
            valid=False, errors=["synthetic validation failure"]
        ),
    )

    reports = run_fhir_pipeline(
        CleaningResult(patients=[_patient()], records=_records()),
        store,
        report_path=tmp_path / "report.txt",
    )

    assert reports[0].valid is False
    persisted = store.get_bundle("p1")
    assert persisted is not None
    assert persisted["valid"] is False
    assert persisted["validation_errors"] == "synthetic validation failure"
    assert store.list_valid_patient_ids() == []
