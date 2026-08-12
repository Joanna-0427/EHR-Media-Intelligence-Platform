import re

import anthropic

from backend.summarize.prompts import SYSTEM_PROMPT


class MockProvider:
    """Deterministic local summarizer for development and graceful fallback."""

    _CLINICAL_KEYWORDS = re.compile(
        r"\b(chief concern|diagnos(?:is|es)|assessment|impression|"
        r"media|image|x-ray|ct|mri|ultrasound|abnormal|anomal|"
        r"elevated|high|low|hypoxia)\b",
        re.IGNORECASE,
    )

    def summarize(self, context: str) -> str:
        blocks = [
            [line.strip() for line in block.splitlines() if line.strip()]
            for block in re.split(r"\n\s*\n", context)
        ]
        lines = [line for block in blocks for line in block]
        clinical_lines = []
        for block in blocks:
            if any(self._CLINICAL_KEYWORDS.search(line) for line in block):
                clinical_lines.extend(
                    line
                    for line in block
                    if self._CLINICAL_KEYWORDS.search(line)
                    or line.casefold().startswith("text:")
                )
        selected = clinical_lines or lines[:4]
        if not selected:
            return "No clinical records were supplied."
        return "Clinical overview: " + " ".join(dict.fromkeys(selected))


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
