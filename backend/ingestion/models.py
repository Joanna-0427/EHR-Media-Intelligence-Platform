from typing import Literal

from pydantic import BaseModel, Field, field_validator


Gender = Literal["male", "female", "other", "unknown"]
ResourceKind = Literal["document", "diagnostic_report"]


class PatientDemographics(BaseModel):
    patient_id: str
    mrn: str | None = None
    name: str
    dob: str
    gender: Gender = "unknown"

    @field_validator("gender", mode="before")
    @classmethod
    def canonicalize_gender(cls, value: object) -> str:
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
        }.get(str(value).strip().lower(), "unknown")


class ClinicalRecord(BaseModel):
    record_id: str
    patient_id: str
    mrn: str | None = None
    resource_kind: ResourceKind
    date: str
    title: str
    text: str


class AuditEntry(BaseModel):
    record_id: str
    field: str
    old_value: str | None = None
    new_value: str | None = None
    reason: str


class CleaningResult(BaseModel):
    patients: list[PatientDemographics] = Field(default_factory=list)
    records: list[ClinicalRecord] = Field(default_factory=list)
    audits: list[AuditEntry] = Field(default_factory=list)
