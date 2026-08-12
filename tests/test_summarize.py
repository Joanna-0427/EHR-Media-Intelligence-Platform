import pytest

from backend.config import Settings
from backend.ingestion.models import ClinicalRecord
from backend.summarize.hashing import patient_content_hash
from backend.summarize.service import DISCLAIMER, summarize_patient


def _record(
    record_id: str = "d1",
    *,
    date: str = "2024-02-01",
    resource_kind: str = "document",
    title: str = "ED Note",
    text: str = "Chief concern: dyspnea and hypoxia",
) -> ClinicalRecord:
    return ClinicalRecord(
        record_id=record_id,
        patient_id="p1",
        resource_kind=resource_kind,
        date=date,
        title=title,
        text=text,
    )


def test_content_hash_includes_date_and_ignores_input_order():
    first = _record()
    later = _record(record_id="d2", date="2024-06-01")

    assert patient_content_hash([first]) != patient_content_hash([later])
    assert patient_content_hash([first]) != patient_content_hash([first, later])
    assert patient_content_hash([first, later]) == patient_content_hash([later, first])


def test_content_hash_distinguishes_field_delimiters_from_content():
    title_contains_separator = _record(title="Diagnosis|Pneumonia", text="confirmed")
    text_contains_separator = _record(title="Diagnosis", text="Pneumonia|confirmed")

    assert patient_content_hash([title_contains_separator]) != patient_content_hash(
        [text_contains_separator]
    )


def test_mock_summary_is_cached_and_bounded(store, monkeypatch):
    from backend.summarize import service

    calls = 0
    original_summarize = service.MockProvider.summarize

    def counting_summarize(self, context):
        nonlocal calls
        calls += 1
        return original_summarize(self, context)

    monkeypatch.setattr(service.MockProvider, "summarize", counting_summarize)
    records = [_record()]
    settings = Settings(anthropic_api_key=None)

    first = summarize_patient("p1", records, store, settings)
    second = summarize_patient("p1", records, store, settings)

    assert first == second
    assert first.source == "mock"
    assert first.confidence == "medium"
    assert first.disclaimer == DISCLAIMER
    assert first.patient_id == "p1"
    assert first.content_hash == patient_content_hash(records)
    assert len(first.summary_text.split()) <= 200
    assert first.summary_text.startswith("Chief Concern:")
    assert "Key Diagnoses:" in first.summary_text
    assert "Recent Media Records:" in first.summary_text
    assert "Flagged Anomalies:" in first.summary_text
    assert calls == 1


@pytest.mark.parametrize(
    ("record_count", "expected"),
    [(0, "low"), (1, "medium"), (2, "high")],
)
def test_confidence_reflects_record_count(store, record_count, expected):
    records = [_record(record_id=f"d{index}") for index in range(record_count)]

    summary = summarize_patient(
        "p1", records, store, Settings(anthropic_api_key=None)
    )

    assert summary.confidence == expected


def test_claude_failure_retries_once_then_falls_back_to_mock(store, monkeypatch):
    from backend.summarize import service

    attempts = 0

    class FailingClaudeProvider:
        def __init__(self, api_key, model):
            assert api_key == "test-key"
            assert model == "test-model"

        def summarize(self, context):
            nonlocal attempts
            attempts += 1
            raise RuntimeError("provider unavailable")

    monkeypatch.setattr(service, "ClaudeProvider", FailingClaudeProvider)

    summary = summarize_patient(
        "p1",
        [_record()],
        store,
        Settings(anthropic_api_key="test-key", anthropic_model="test-model"),
    )

    assert attempts == 2
    assert summary.source == "mock"


def test_claude_summary_is_used_and_limited_to_200_words(store, monkeypatch):
    from backend.summarize import service

    class SuccessfulClaudeProvider:
        def __init__(self, api_key, model):
            pass

        def summarize(self, context):
            return " ".join(f"word-{index}" for index in range(250))

    monkeypatch.setattr(service, "ClaudeProvider", SuccessfulClaudeProvider)

    summary = summarize_patient(
        "p1",
        [_record()],
        store,
        Settings(anthropic_api_key="test-key"),
    )

    assert summary.source == "claude"
    assert len(summary.summary_text.split()) == 200


def test_claude_summary_word_cap_preserves_section_newlines(store, monkeypatch):
    from backend.summarize import service

    sections = "\n".join(
        [
            "Chief Concern: " + " ".join(f"w{i}" for i in range(60)),
            "Key Diagnoses: " + " ".join(f"w{i}" for i in range(60)),
            "Recent Media Records: " + " ".join(f"w{i}" for i in range(60)),
            "Flagged Anomalies: " + " ".join(f"w{i}" for i in range(60)),
        ]
    )

    class SuccessfulClaudeProvider:
        def __init__(self, api_key, model):
            pass

        def summarize(self, context):
            return sections

    monkeypatch.setattr(service, "ClaudeProvider", SuccessfulClaudeProvider)

    summary = summarize_patient(
        "p1",
        [_record()],
        store,
        Settings(anthropic_api_key="test-key"),
    )

    assert len(summary.summary_text.split()) <= 200
    # Newlines between sections must survive truncation instead of being
    # collapsed into a single space-joined line.
    assert summary.summary_text.count("\n") == 3
    assert summary.summary_text.startswith("Chief Concern:")
    assert "Key Diagnoses:" in summary.summary_text
    assert "Recent Media Records:" in summary.summary_text
    assert "Flagged Anomalies:" in summary.summary_text


def test_word_cap_preserves_all_four_headings_when_sections_are_very_long(
    store, monkeypatch
):
    from backend.summarize import service

    sections = "\n".join(
        [
            "Chief Concern: " + " ".join(f"concern{i}" for i in range(120)),
            "Key Diagnoses: " + " ".join(f"diagnosis{i}" for i in range(120)),
            "Recent Media Records: " + " ".join(f"media{i}" for i in range(120)),
            "Flagged Anomalies: " + " ".join(f"anomaly{i}" for i in range(120)),
        ]
    )

    class LongSummaryProvider:
        def __init__(self, api_key, model):
            pass

        def summarize(self, context):
            return sections

    monkeypatch.setattr(service, "ClaudeProvider", LongSummaryProvider)

    summary = summarize_patient(
        "p1",
        [_record()],
        store,
        Settings(anthropic_api_key="test-key"),
    )

    assert len(summary.summary_text.split()) <= 200
    assert summary.summary_text.startswith("Chief Concern:")
    assert "Key Diagnoses:" in summary.summary_text
    assert "Recent Media Records:" in summary.summary_text
    assert "Flagged Anomalies:" in summary.summary_text
    assert summary.summary_text.count("\n") == 3


def test_truncate_words_preserving_newlines_drops_trailing_sections():
    from backend.summarize.service import _truncate_lines_preserving_newlines

    text = "one two three\nfour five six\nseven eight nine"

    assert _truncate_lines_preserving_newlines(text, 4) == "one two three\nfour"
    assert _truncate_lines_preserving_newlines(text, 9) == text
    assert _truncate_lines_preserving_newlines(text, 100) == text


def test_truncate_required_sections_preserves_all_headings():
    from backend.summarize.service import _truncate_words_preserving_newlines

    text = "\n".join(
        [
            "Chief Concern: " + " ".join(f"a{i}" for i in range(100)),
            "Key Diagnoses: " + " ".join(f"b{i}" for i in range(100)),
            "Recent Media Records: " + " ".join(f"c{i}" for i in range(100)),
            "Flagged Anomalies: " + " ".join(f"d{i}" for i in range(100)),
        ]
    )

    truncated = _truncate_words_preserving_newlines(text, 200)

    assert len(truncated.split()) <= 200
    assert truncated.startswith("Chief Concern:")
    assert "Key Diagnoses:" in truncated
    assert "Recent Media Records:" in truncated
    assert "Flagged Anomalies:" in truncated
    assert truncated.count("\n") == 3


def test_mock_provider_produces_all_four_required_sections():
    from backend.summarize.providers import MockProvider

    summary = MockProvider().summarize("No clinical records were supplied.")

    assert summary.startswith("Chief Concern:")
    assert "Key Diagnoses:" in summary
    assert "Recent Media Records:" in summary
    assert "Flagged Anomalies:" in summary


def test_mock_provider_synthesizes_across_multiple_records_without_scaffolding():
    from backend.summarize.providers import MockProvider

    context = (
        "Date: 2024-02-01\n"
        "Kind: document\n"
        "Title: ED Note\n"
        "Text: Chief concern: dyspnea and hypoxia\n"
        "\n"
        "Date: 2024-02-02\n"
        "Kind: diagnostic_report\n"
        "Title: Chest CT\n"
        "Text: CT showed abnormal opacity in the right lower lobe"
    )

    summary = MockProvider().summarize(context)

    assert "dyspnea" in summary
    assert "hypoxia" in summary
    assert "Chest CT" in summary or "CT showed abnormal opacity" in summary
    # The synthesized prose must not leak the raw record scaffolding verbatim.
    assert "Date:" not in summary
    assert "Kind:" not in summary
    assert "Title:" not in summary
    assert "Text:" not in summary


def test_mock_provider_keeps_body_text_for_clinical_record_titles():
    from backend.summarize.providers import MockProvider

    context = (
        "Date: 2024-02-01\n"
        "Kind: condition\n"
        "Title: Diagnosis\n"
        "Text: Pneumonia"
    )

    summary = MockProvider().summarize(context)

    assert "Pneumonia" in summary
    assert "Key Diagnoses:" in summary


def test_mock_provider_reports_no_anomalies_when_none_present():
    from backend.summarize.providers import MockProvider

    context = "Date: 2024-02-01\nKind: document\nTitle: Wellness Check\nText: Patient reports feeling well."

    summary = MockProvider().summarize(context)

    assert "Flagged Anomalies: None identified from supplied records." in summary


def test_claude_provider_calls_messages_api(monkeypatch):
    from backend.summarize import providers

    captured = {}

    class Messages:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type(
                "Response",
                (),
                {"content": [type("TextBlock", (), {"text": "Clinical summary"})()]},
            )()

    class Client:
        messages = Messages()

    monkeypatch.setattr(
        providers.anthropic, "Anthropic", lambda *, api_key: Client()
    )

    summary = providers.ClaudeProvider("test-key", "test-model").summarize("context")

    assert summary == "Clinical summary"
    assert captured["model"] == "test-model"
    assert captured["messages"] == [{"role": "user", "content": "context"}]
