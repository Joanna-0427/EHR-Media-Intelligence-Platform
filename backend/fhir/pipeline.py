from pathlib import Path

from backend.config import get_settings
from backend.db.store import SQLiteStore
from backend.fhir.mapper import build_patient_bundle
from backend.fhir.validate import ValidationReport, validate_bundle
from backend.ingestion.models import CleaningResult

_EMPTY_BUNDLE_JSON = "{}"


def _format_report(report: ValidationReport) -> str:
    status = "valid" if report.valid else "invalid"
    line = f"{report.patient_id}: {status}"
    if report.errors:
        line += f" - {'; '.join(report.errors)}"
    return line


def run_fhir_pipeline(
    cleaning: CleaningResult,
    store: SQLiteStore,
    report_path: Path | None = None,
) -> list[ValidationReport]:
    reports: list[ValidationReport] = []

    for patient in cleaning.patients:
        patient_records = [
            record
            for record in cleaning.records
            if record.patient_id == patient.patient_id
        ]
        try:
            bundle = build_patient_bundle(patient, patient_records)
            validation = validate_bundle(bundle)
            report = validation.model_copy(update={"patient_id": patient.patient_id})
            bundle_json = bundle.model_dump_json()
        except Exception as exc:  # noqa: BLE001 - isolate one bad patient from the rest
            report = ValidationReport(
                patient_id=patient.patient_id,
                valid=False,
                errors=[f"mapping_failed: {exc}"],
            )
            bundle_json = _EMPTY_BUNDLE_JSON

        store.upsert_bundle(
            patient_id=patient.patient_id,
            bundle_json=bundle_json,
            valid=report.valid,
            validation_errors="\n".join(report.errors),
        )
        reports.append(report)

    destination = (
        report_path
        if report_path is not None
        else get_settings().processed_dir / "fhir_validation_report.txt"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        "\n".join(_format_report(report) for report in reports)
        + ("\n" if reports else ""),
        encoding="utf-8",
    )
    return reports
