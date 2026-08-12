from backend.ingestion.models import ClinicalRecord

DISCLAIMER = (
    "This summary is AI-generated and is not a clinical decision or medical advice."
)

SYSTEM_PROMPT = """Summarize the supplied clinical records in no more than 200 words.
Synthesize across ALL supplied records into exactly four sections, in this order,
each starting on its own line with the heading text followed by a colon:

Chief Concern: <one or two sentences>
Key Diagnoses: <one or two sentences, or "None identified from supplied records.">
Recent Media Records: <one or two sentences about imaging/labs, or "None identified from supplied records.">
Flagged Anomalies: <one or two sentences, or "None identified from supplied records.">

Use only facts in the records, make uncertainty explicit, and do not give medical
advice. Never quote or reproduce the raw "Date:"/"Kind:"/"Title:"/"Text:" record
scaffolding verbatim; write natural clinical prose instead."""


def build_context(records: list[ClinicalRecord]) -> str:
    if not records:
        return "No clinical records were supplied."

    sections = []
    for record in sorted(
        records,
        key=lambda item: (
            item.date,
            item.resource_kind,
            item.title,
            item.text,
        ),
    ):
        sections.append(
            "\n".join(
                (
                    f"Date: {record.date}",
                    f"Kind: {record.resource_kind}",
                    f"Title: {record.title}",
                    f"Text: {record.text}",
                )
            )
        )
    return "\n\n".join(sections)
