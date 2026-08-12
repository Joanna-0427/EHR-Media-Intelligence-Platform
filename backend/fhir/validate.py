from typing import Any

from fhir.resources.R4B.bundle import Bundle
from pydantic import BaseModel, Field, ValidationError


class ValidationReport(BaseModel):
    patient_id: str | None = None
    valid: bool
    errors: list[str] = Field(default_factory=list)


def _resource_type(resource: Any) -> str:
    return resource.get_resource_type()


def validate_bundle(bundle: Any) -> ValidationReport:
    try:
        if isinstance(bundle, Bundle):
            parsed = Bundle.model_validate(bundle.model_dump())
        else:
            parsed = Bundle.model_validate(bundle)
    except (ValidationError, TypeError, ValueError) as exc:
        return ValidationReport(valid=False, errors=[str(exc)])

    errors: list[str] = []
    if parsed.type != "collection":
        errors.append("Bundle.type must be collection")

    resources = [
        entry.resource
        for entry in parsed.entry or []
        if entry.resource is not None
    ]
    patients = [
        resource for resource in resources if _resource_type(resource) == "Patient"
    ]
    if not patients:
        errors.append("Bundle must contain a Patient resource")

    clinical_resources = [
        resource
        for resource in resources
        if _resource_type(resource) in {"DocumentReference", "DiagnosticReport"}
    ]
    if not clinical_resources:
        errors.append(
            "Bundle must contain at least one clinical resource: "
            "DocumentReference or DiagnosticReport"
        )

    patient_references = {
        f"Patient/{patient.id}" for patient in patients if patient.id is not None
    }
    for resource in resources:
        resource_type = _resource_type(resource)
        if resource_type not in {
            "DocumentReference",
            "DiagnosticReport",
        }:
            continue
        subject = getattr(resource, "subject", None)
        reference = subject.reference if subject is not None else None
        if reference not in patient_references:
            errors.append(
                f"{resource_type}/{resource.id} has an invalid Patient reference"
            )

    return ValidationReport(valid=not errors, errors=errors)
