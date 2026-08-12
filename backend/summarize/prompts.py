from backend.ingestion.models import ClinicalRecord

DISCLAIMER = (
    "This summary is AI-generated and is not a clinical decision or medical advice."
)

SYSTEM_PROMPT = """Summarize the supplied clinical records in no more than 200 words.
Prioritize the chief concern, diagnoses, relevant media findings, and anomalies.
Use only facts in the records, make uncertainty explicit, and do not give medical advice."""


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
