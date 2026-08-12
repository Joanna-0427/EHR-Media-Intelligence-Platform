from typing import Literal

from pydantic import BaseModel

from backend.config import Settings
from backend.db.store import SQLiteStore
from backend.ingestion.models import ClinicalRecord
from backend.summarize.hashing import patient_content_hash
from backend.summarize.prompts import DISCLAIMER, build_context
from backend.summarize.providers import ClaudeProvider, MockProvider


class ClinicalSummary(BaseModel):
    summary_text: str
    confidence: Literal["high", "medium", "low"]
    disclaimer: str
    source: Literal["claude", "mock"]
    patient_id: str
    content_hash: str


def summarize_patient(
    patient_id: str,
    records: list[ClinicalRecord],
    store: SQLiteStore,
    settings: Settings,
) -> ClinicalSummary:
    content_hash = patient_content_hash(records)
    cached = store.get_summary(patient_id, content_hash)
    if cached is not None:
        return ClinicalSummary(**cached)

    context = build_context(records)
    summary_text: str | None = None
    source: Literal["claude", "mock"] = "mock"

    if settings.anthropic_api_key:
        for _ in range(2):
            try:
                summary_text = ClaudeProvider(
                    settings.anthropic_api_key,
                    settings.anthropic_model,
                ).summarize(context)
                source = "claude"
                break
            except Exception:
                continue

    if summary_text is None:
        summary_text = MockProvider().summarize(context)

    summary = ClinicalSummary(
        summary_text=_truncate_words_preserving_newlines(summary_text, 200),
        confidence=_confidence(len(records)),
        disclaimer=DISCLAIMER,
        source=source,
        patient_id=patient_id,
        content_hash=content_hash,
    )
    store.upsert_summary(summary.model_dump())
    return summary


def _truncate_words_preserving_newlines(text: str, max_words: int) -> str:
    """Cap ``text`` at ``max_words`` words without collapsing its line structure.

    A naive ``" ".join(text.split()[:max_words])`` flattens every newline to a
    single space, which destroys the four-section heading layout the mock/Claude
    providers produce. This truncates word-by-word, line-by-line instead, so
    sections after the cut point are dropped wholesale and the last surviving
    line keeps only as many words as remain in the budget.
    """
    remaining = max_words
    kept_lines: list[str] = []
    for line in text.split("\n"):
        if remaining <= 0:
            break
        words = line.split()
        if len(words) <= remaining:
            kept_lines.append(line)
            remaining -= len(words)
        else:
            kept_lines.append(" ".join(words[:remaining]))
            remaining = 0
    return "\n".join(kept_lines)


def _confidence(record_count: int) -> Literal["high", "medium", "low"]:
    if record_count >= 2:
        return "high"
    if record_count == 1:
        return "medium"
    return "low"
