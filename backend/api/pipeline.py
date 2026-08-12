"""End-to-end pipeline: ingest -> fhir -> summarize -> sync embeddings."""

from backend.config import Settings
from backend.db.store import SQLiteStore
from backend.fhir.pipeline import run_fhir_pipeline
from backend.ingestion.pipeline import run_ingestion
from backend.search.index import ChromaIndex
from backend.search.service import retract_invalid_patient_embeddings, sync_embeddings
from backend.summarize.service import summarize_patient

DEFAULT_JSON_FILENAME = "ehr_export.json"
DEFAULT_CSV_FILENAME = "scanned_notes.csv"


def run_full_pipeline(
    settings: Settings, store: SQLiteStore, index: ChromaIndex
) -> dict:
    """Run ingest -> FHIR -> summarize -> embedding sync for the default raw files.

    Only patients with a valid FHIR bundle are summarized and indexed for
    search, per the design's "invalid bundles are not searchable" rule.
    """
    store.init_schema()

    json_path = settings.raw_dir / DEFAULT_JSON_FILENAME
    csv_path = settings.raw_dir / DEFAULT_CSV_FILENAME
    cleaning = run_ingestion(json_path, csv_path, store)

    report_path = settings.processed_dir / "fhir_validation_report.txt"
    reports = run_fhir_pipeline(cleaning, store, report_path=report_path)
    valid_patient_ids = {report.patient_id for report in reports if report.valid}
    retract_invalid_patient_embeddings(store, index, valid_patient_ids)

    patients_by_id = {patient.patient_id: patient for patient in cleaning.patients}
    records_by_patient: dict[str, list] = {}
    for record in cleaning.records:
        records_by_patient.setdefault(record.patient_id, []).append(record)

    summarized = 0
    indexed_patients = 0
    for patient_id in sorted(valid_patient_ids):
        patient = patients_by_id.get(patient_id)
        if patient is None:
            continue
        patient_records = records_by_patient.get(patient_id, [])

        summary = summarize_patient(patient_id, patient_records, store, settings)
        summarized += 1

        sync_embeddings(
            store=store,
            index=index,
            patient_id=patient_id,
            patient_name=patient.name,
            mrn=patient.mrn,
            records=patient_records,
            summary_snippet=summary.summary_text,
        )
        indexed_patients += 1

    return {
        "patients_ingested": len(cleaning.patients),
        "records_ingested": len(cleaning.records),
        "bundles_valid": len(valid_patient_ids),
        "bundles_invalid": len(reports) - len(valid_patient_ids),
        "summarized": summarized,
        "indexed_patients": indexed_patients,
    }
