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


def test_mock_provider_extracts_clinically_relevant_lines():
    from backend.summarize.providers import MockProvider

    context = (
        "Date: 2024-02-01\n"
        "Title: ED Note\n"
        "Text: Chief concern: dyspnea\n"
        "Text: CT showed abnormal opacity"
    )

    summary = MockProvider().summarize(context)

    assert "dyspnea" in summary
    assert "CT showed abnormal opacity" in summary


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
