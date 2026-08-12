from fhir.resources.R4B.bundle import Bundle

from backend.ingestion.models import ClinicalRecord, PatientDemographics


def _instant(value: str) -> str:
    if len(value) == 10:
        return f"{value}T00:00:00Z"
    return value


def _patient_resource(patient: PatientDemographics) -> dict:
    resource = {
        "resourceType": "Patient",
        "id": patient.patient_id,
        "name": [{"text": patient.name}],
        "birthDate": patient.dob,
        "gender": patient.gender,
    }
    if patient.mrn:
        resource["identifier"] = [
            {"system": "urn:oid:ehr-mrn", "value": patient.mrn}
        ]
    return resource


def _document_reference(record: ClinicalRecord) -> dict:
    return {
        "resourceType": "DocumentReference",
        "id": record.record_id,
        "status": "current",
        "type": {"text": record.title},
        "subject": {"reference": f"Patient/{record.patient_id}"},
        "date": _instant(record.date),
        "description": record.text,
        "content": [{"attachment": {"title": record.title}}],
    }


def _diagnostic_report(record: ClinicalRecord) -> dict:
    return {
        "resourceType": "DiagnosticReport",
        "id": record.record_id,
        "status": "final",
        "code": {"text": record.title},
        "subject": {"reference": f"Patient/{record.patient_id}"},
        "effectiveDateTime": record.date,
        "conclusion": record.text,
    }


def build_patient_bundle(
    patient: PatientDemographics, records: list[ClinicalRecord]
) -> Bundle:
    entries = [
        {
            "fullUrl": f"Patient/{patient.patient_id}",
            "resource": _patient_resource(patient),
        }
    ]
    for record in records:
        if record.patient_id != patient.patient_id:
            continue
        if record.resource_kind == "document":
            resource = _document_reference(record)
        else:
            resource = _diagnostic_report(record)
        entries.append(
            {
                "fullUrl": f"{resource['resourceType']}/{record.record_id}",
                "resource": resource,
            }
        )

    bundle = Bundle.model_validate(
        {"resourceType": "Bundle", "type": "collection", "entry": entries}
    )
    # fhir.resources 8 removed the instance attribute used by earlier releases.
    # Keep the mapper's public objects compatible with both supported APIs.
    for entry in bundle.entry or []:
        if entry.resource is not None and not hasattr(
            entry.resource, "resource_type"
        ):
            object.__setattr__(
                entry.resource,
                "resource_type",
                entry.resource.get_resource_type(),
            )
    return bundle
