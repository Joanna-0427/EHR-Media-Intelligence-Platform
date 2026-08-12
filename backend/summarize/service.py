from typing import Literal

from pydantic import BaseModel

from backend.config import Settings
from backend.db.store import SQLiteStore
from backend.ingestion.models import ClinicalRecord
from backend.summarize.hashing import patient_content_hash
from backend.summarize.prompts import DISCLAIMER, build_context
from backend.summarize.providers import ClaudeProvider, MockProvider

_REQUIRED_SECTION_LABELS = (
    "Chief Concern:",
    "Key Diagnoses:",
    "Recent Media Records:",
    "Flagged Anomalies:",
)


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
    providers produce. When all four required section headings are present, body
    text is trimmed from the longest sections first so every heading survives.
    Otherwise this falls back to line-by-line truncation.
    """
    sections = _parse_required_sections(text)
    if sections is not None:
        return _truncate_required_sections(sections, max_words)
    return _truncate_lines_preserving_newlines(text, max_words)


def _parse_required_sections(
    text: str,
) -> list[tuple[str, list[str]]] | None:
    sections: list[tuple[str, list[str]]] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        for label in _REQUIRED_SECTION_LABELS:
            if stripped.startswith(label):
                body = stripped[len(label) :].strip()
                sections.append((label, body.split()))
                break
        else:
            return None
    if len(sections) != len(_REQUIRED_SECTION_LABELS):
        return None
    if [label for label, _ in sections] != list(_REQUIRED_SECTION_LABELS):
        return None
    return sections


def _truncate_required_sections(
    sections: list[tuple[str, list[str]]],
    max_words: int,
) -> str:
    labels = [label for label, _ in sections]
    bodies = [list(body) for _, body in sections]

    def word_count() -> int:
        return sum(len(label.split()) + len(body) for label, body in zip(labels, bodies))

    while word_count() > max_words:
        trim_index = max(range(len(bodies)), key=lambda index: len(bodies[index]))
        if not bodies[trim_index]:
            break
        bodies[trim_index].pop()

    lines: list[str] = []
    for label, body in zip(labels, bodies):
        if body:
            lines.append(f"{label} {' '.join(body)}")
        else:
            lines.append(label)
    return "\n".join(lines)


def _truncate_lines_preserving_newlines(text: str, max_words: int) -> str:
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
