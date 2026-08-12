import re
from dataclasses import dataclass

import anthropic

from backend.summarize.prompts import SYSTEM_PROMPT

_FIELD_LINE = re.compile(r"^(date|kind|title|text):\s*(.*)$", re.IGNORECASE)
_CHIEF_CONCERN = re.compile(r"chief concern:?\s*(.+)", re.IGNORECASE)
_DIAGNOSIS_KEYWORDS = re.compile(
    r"\b(diagnos(?:is|ed|es)?|assessment|impression)\b", re.IGNORECASE
)
_MEDIA_KEYWORDS = re.compile(
    r"\b(media|imaging|image|x-ray|xray|ct|mri|ultrasound|scan)\b", re.IGNORECASE
)
_ANOMALY_KEYWORDS = re.compile(
    r"\b(abnormal|anomal(?:y|ies)?|elevated|hypoxia|critical|flagged)\b",
    re.IGNORECASE,
)
_NONE_IDENTIFIED = "None identified from supplied records."


@dataclass
class _RecordBlock:
    date: str = ""
    kind: str = ""
    title: str = ""
    text: str = ""

    @property
    def combined(self) -> str:
        return " ".join(part for part in (self.title, self.text) if part).strip()


def _parse_blocks(context: str) -> list[_RecordBlock]:
    blocks: list[_RecordBlock] = []
    for raw_block in re.split(r"\n\s*\n", context.strip()):
        block = _RecordBlock()
        for line in raw_block.splitlines():
            match = _FIELD_LINE.match(line.strip())
            if match is None:
                continue
            setattr(block, match.group(1).lower(), match.group(2).strip())
        if block.title or block.text:
            blocks.append(block)
    return blocks


def _dedupe(snippets: list[str]) -> str:
    unique = [snippet for snippet in dict.fromkeys(snippets) if snippet]
    return "; ".join(unique)


class MockProvider:
    """Deterministic local summarizer for development and graceful fallback.

    Parses the ``Date:``/``Kind:``/``Title:``/``Text:`` scaffolding produced by
    ``build_context`` back into per-record fields, then synthesizes prose for
    each required section instead of echoing the raw field labels/lines.
    """

    def summarize(self, context: str) -> str:
        blocks = _parse_blocks(context)
        if not blocks:
            return "\n".join(
                (
                    "Chief Concern: No clinical records were supplied.",
                    f"Key Diagnoses: {_NONE_IDENTIFIED}",
                    f"Recent Media Records: {_NONE_IDENTIFIED}",
                    f"Flagged Anomalies: {_NONE_IDENTIFIED}",
                )
            )

        return "\n".join(
            (
                f"Chief Concern: {self._chief_concern(blocks)}",
                f"Key Diagnoses: {self._section(blocks, _DIAGNOSIS_KEYWORDS)}",
                "Recent Media Records: "
                f"{self._section(blocks, _MEDIA_KEYWORDS, kinds={'diagnostic_report'})}",
                f"Flagged Anomalies: {self._section(blocks, _ANOMALY_KEYWORDS)}",
            )
        )

    @staticmethod
    def _chief_concern(blocks: list[_RecordBlock]) -> str:
        for block in sorted(blocks, key=lambda item: item.date):
            match = _CHIEF_CONCERN.search(block.combined)
            if match:
                return match.group(1).strip().rstrip(".") or _NONE_IDENTIFIED
        return blocks[0].combined or "Not explicitly documented."

    @staticmethod
    def _section(
        blocks: list[_RecordBlock],
        keywords: re.Pattern,
        *,
        kinds: set[str] | None = None,
    ) -> str:
        matched = [
            block
            for block in sorted(blocks, key=lambda item: item.date, reverse=True)
            if (kinds is not None and block.kind.lower() in kinds)
            or keywords.search(block.combined)
        ]
        summary = _dedupe([block.combined for block in matched])
        return summary or _NONE_IDENTIFIED


class ClaudeProvider:
    def __init__(self, api_key: str, model: str) -> None:
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def summarize(self, context: str) -> str:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=500,
            temperature=0,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": context}],
        )
        text_parts = [
            block.text
            for block in response.content
            if getattr(block, "text", None)
        ]
        summary = "\n".join(text_parts).strip()
        if not summary:
            raise ValueError("Claude returned an empty summary")
        return summary
