# EHR Media Intelligence Platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a modular Python + FastAPI pipeline that ingests messy synthetic EHR data, maps to FHIR R4, summarizes with Claude (mock fallback), and serves a Vanilla JS + Tailwind semantic search UI.

**Architecture:** Package-per-stage under `backend/` (`ingestion` → `fhir` → `summarize` → `search`) with SQLite for bundles/summaries/quarantine/audit, ChromaDB for embeddings, and FastAPI mounting static `frontend/`. Pipeline orchestration lives in `backend/api/pipeline.py`; re-runs are idempotent via content hashes and Chroma delete-before-replace.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, fhir.resources, Anthropic SDK, sentence-transformers (`all-MiniLM-L6-v2`), chromadb, SQLite, pytest, Vanilla JS + Tailwind CDN.

## Global Constraints

- Synthetic data only — no real patient PHI
- Summary ≤ 200 words; always include AI disclaimer + `confidence`
- Summary cache key: `patient_id + hash(ordered (date, resource_kind, title, text) tuples)`
- Dedup key: `(mrn or patient_id, date, hash(title+text))`
- `POST /search` body-only params: `query`, optional `resource_type`, `date_from`, `date_to`
- Tests use temp-dir fixtures for SQLite/Chroma — never `data/store/` or `data/chroma/`
- One git commit per major assessment task (Tasks 1–5 below map to those commits after scaffold)

**Spec:** `docs/superpowers/specs/2026-08-11-ehr-media-intelligence-design.md`

---

## File Structure

```
backend/
  __init__.py
  config.py                 # paths, env (ANTHROPIC_API_KEY), Settings
  db/
    __init__.py
    schema.py               # CREATE TABLE statements
    store.py                # SQLiteStore: bundles, summaries, audit, quarantine
  ingestion/
    __init__.py
    models.py               # PatientDemographics, ClinicalRecord, AuditEntry, CleaningResult
    loaders.py              # load_json, load_csv
    cleaners.py             # normalize_date, gender, mrn, dedupe, id conflict, quarantine
    pipeline.py             # run_ingestion(paths, store) -> CleaningResult
  fhir/
    __init__.py
    mapper.py               # to Patient / DocumentReference / DiagnosticReport / Bundle
    validate.py             # validate_bundle -> ValidationReport
    pipeline.py             # map + validate + persist
  summarize/
    __init__.py
    hashing.py              # patient_content_hash(records)
    prompts.py              # system + user prompt builders
    providers.py            # ClaudeProvider, MockProvider
    service.py              # summarize_patient with cache + retry
  search/
    __init__.py
    embeddings.py           # SentenceTransformer wrapper
    index.py                # ChromaIndex: upsert, delete, query
    service.py              # SearchRequest / SearchHit / search()
  api/
    __init__.py
    schemas.py              # request/response Pydantic models
    pipeline.py             # full run: ingest→fhir→summarize→index
    app.py                  # FastAPI app + routes + static mount
frontend/
  index.html
  app.js
  styles.css                # minimal custom CSS on top of Tailwind
data/raw/
  ehr_export.json
  scanned_notes.csv
data/processed/             # quarantine.jsonl optional mirror
data/store/                 # runtime sqlite (gitignored)
data/chroma/                # runtime chroma (gitignored)
tests/
  conftest.py               # tmp_path fixtures for db + chroma
  test_cleaning.py
  test_fhir.py
  test_summarize.py
  test_search.py
  test_api.py
requirements.txt
pyproject.toml              # optional; requirements.txt is enough
.env.example
.gitignore
README.md
WRITEUP.md                  # ≤1 page submission write-up
```

---

### Task 0: Project Scaffold

**Files:**
- Create: `requirements.txt`, `.gitignore`, `.env.example`, `backend/__init__.py`, `backend/config.py`, `backend/db/__init__.py`, `backend/db/schema.py`, `backend/db/store.py`, `tests/conftest.py`
- Create: `data/raw/.gitkeep`, `data/processed/.gitkeep`, `data/store/.gitkeep`, `data/chroma/.gitkeep`

**Interfaces:**
- Produces: `Settings` with `project_root`, `raw_dir`, `store_path`, `chroma_dir`, `anthropic_api_key`, `anthropic_model`
- Produces: `SQLiteStore(db_path: Path)` with `init_schema()`, quarantine/audit/bundle/summary CRUD stubs used by later tasks

- [ ] **Step 1: Add dependencies and ignore rules**

`requirements.txt`:
```
fastapi>=0.115.0
uvicorn[standard]>=0.32.0
pydantic>=2.9.0
pydantic-settings>=2.6.0
fhir.resources>=7.1.0
anthropic>=0.39.0
sentence-transformers>=3.3.0
chromadb>=0.5.23
python-dateutil>=2.9.0
pytest>=8.3.0
httpx>=0.27.0
```

`.gitignore`:
```
__pycache__/
*.py[cod]
.venv/
venv/
.env
data/store/*.db
data/chroma/**
!data/chroma/.gitkeep
data/processed/quarantine.jsonl
.pytest_cache/
.DS_Store
*.egg-info/
```

`.env.example`:
```
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-3-5-haiku-latest
```

- [ ] **Step 2: Implement config + SQLite schema/store**

`backend/config.py`:
```python
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    project_root: Path = ROOT
    raw_dir: Path = ROOT / "data" / "raw"
    processed_dir: Path = ROOT / "data" / "processed"
    store_path: Path = ROOT / "data" / "store" / "ehr.db"
    chroma_dir: Path = ROOT / "data" / "chroma"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-3-5-haiku-latest"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

def get_settings() -> Settings:
    return Settings()
```

`backend/db/schema.py` — tables: `audit_log`, `quarantine`, `fhir_bundles`, `summaries`, `indexed_records` (track `record_id`, `content_hash` for Chroma replace).

`backend/db/store.py` — class `SQLiteStore`:
```python
class SQLiteStore:
    def __init__(self, db_path: Path): ...
    def init_schema(self) -> None: ...
    def add_quarantine(self, *, reason: str, source_format: str, raw_payload: str) -> int: ...
    def add_audit(self, entry: dict) -> None: ...
    def upsert_bundle(self, patient_id: str, bundle_json: str, valid: bool, validation_errors: str) -> None: ...
    def get_bundle(self, patient_id: str) -> dict | None: ...
    def list_valid_patient_ids(self) -> list[str]: ...
    def get_summary(self, patient_id: str, content_hash: str) -> dict | None: ...
    def upsert_summary(self, row: dict) -> None: ...
    def get_indexed_hash(self, record_id: str) -> str | None: ...
    def set_indexed_hash(self, record_id: str, content_hash: str) -> None: ...
    def delete_indexed(self, record_id: str) -> None: ...
    def list_indexed_record_ids(self) -> set[str]: ...
```

- [ ] **Step 3: Add pytest isolation fixtures**

`tests/conftest.py`:
```python
import pytest
from backend.db.store import SQLiteStore

@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"

@pytest.fixture
def store(db_path):
    s = SQLiteStore(db_path)
    s.init_schema()
    return s

@pytest.fixture
def chroma_dir(tmp_path):
    d = tmp_path / "chroma"
    d.mkdir()
    return d
```

- [ ] **Step 4: Smoke-test store init**

Create `tests/test_store.py`:
```python
def test_init_schema_and_quarantine(store):
    qid = store.add_quarantine(reason="missing patient_id", source_format="csv", raw_payload='{"x":1}')
    assert qid >= 1
```

Run: `python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && pytest tests/test_store.py -v`  
Expected: PASS

- [ ] **Step 5: Commit scaffold**

```bash
git add requirements.txt .gitignore .env.example backend tests data
git commit -m "chore: scaffold project layout, settings, and SQLite store"
```

---

### Task 1: Data Ingestion & Cleaning

**Files:**
- Create: `backend/ingestion/models.py`, `loaders.py`, `cleaners.py`, `pipeline.py`, `__init__.py`
- Create: `data/raw/ehr_export.json`, `data/raw/scanned_notes.csv`
- Test: `tests/test_cleaning.py`

**Interfaces:**
- Consumes: `SQLiteStore.add_quarantine`, `add_audit`
- Produces:
  - `PatientDemographics`, `ClinicalRecord`, `AuditEntry`, `CleaningResult`
  - `normalize_date(value: str) -> str | None`
  - `normalize_gender(value: str | None) -> str`
  - `normalize_mrn(value: str | None) -> str | None`
  - `run_ingestion(json_path: Path, csv_path: Path, store: SQLiteStore) -> CleaningResult`

- [ ] **Step 1: Write failing cleaning tests**

`tests/test_cleaning.py`:
```python
from backend.ingestion.cleaners import (
    normalize_date,
    deduplicate_records,
    resolve_patient_id_conflicts,
)
from backend.ingestion.models import ClinicalRecord, PatientDemographics

def test_normalize_date_multiple_formats():
    assert normalize_date("03/15/2024") == "2024-03-15"
    assert normalize_date("2024-03-15") == "2024-03-15"
    assert normalize_date("Mar 15 2024") == "2024-03-15"
    assert normalize_date("not-a-date") is None

def test_deduplicate_keeps_different_dates_same_text():
    a = ClinicalRecord(
        record_id="r1", patient_id="p1", resource_kind="document",
        date="2024-01-01", title="Note", text="Chest pain",
    )
    b = ClinicalRecord(
        record_id="r2", patient_id="p1", resource_kind="document",
        date="2024-06-01", title="Note", text="Chest pain",
    )
    c = ClinicalRecord(
        record_id="r3", patient_id="p1", resource_kind="document",
        date="2024-01-01", title="Note", text="Chest pain",
    )
    kept, audits = deduplicate_records([a, b, c])
    ids = {r.record_id for r in kept}
    assert ids == {"r1", "r2"}
    assert any(a.reason == "duplicate_record" for a in audits)

def test_resolve_conflicting_mrns_same_name_dob():
    p1 = PatientDemographics(
        patient_id="id-a", mrn="MRN001", name="Jane Doe",
        dob="1990-01-01", gender="female",
    )
    p2 = PatientDemographics(
        patient_id="id-b", mrn="", name="Jane Doe",
        dob="1990-01-01", gender="F",
    )
    patients, audits = resolve_patient_id_conflicts([p1, p2])
    assert len(patients) == 1
    assert patients[0].mrn == "MRN001"
    assert any("conflict" in a.reason for a in audits)
```

- [ ] **Step 2: Run tests — expect FAIL**

Run: `pytest tests/test_cleaning.py -v`  
Expected: FAIL (import / not defined)

- [ ] **Step 3: Implement models + cleaners + loaders**

`backend/ingestion/models.py` — Pydantic v2 models per spec (`gender` Literal; `resource_kind` Literal).

`backend/ingestion/cleaners.py` — implement:
- `normalize_date` via `dateutil.parser.parse` with try/except → ISO date or `None`
- `normalize_gender`: map `M/F/Male/Female/Other/Unk` → canonical; default `unknown`
- `normalize_mrn`: strip spaces, uppercase, remove hyphens; empty → `None`
- `text_hash(title, text) -> str` (sha256 hex of `title|text`)
- `deduplicate_records(records) -> tuple[list[ClinicalRecord], list[AuditEntry]]` keyed by `(patient_id, date, text_hash)`
- `resolve_patient_id_conflicts(patients) -> ...` group by `(name.lower(), dob)`; prefer non-empty MRN; merge patient_ids via audit noting survivor `patient_id`
- When merging patients, remap record `patient_id`s in `run_ingestion`

`backend/ingestion/loaders.py`:
- JSON shape:
```json
{
  "patients": [{"patient_id": "...", "mrn": "...", "name": "...", "dob": "...", "gender": "..."}],
  "records": [{"record_id": "...", "patient_id": "...", "type": "note|lab", "date": "...", "title": "...", "text": "..."}]
}
```
- CSV columns: `record_id,patient_id,mrn,name,dob,gender,type,date,title,text`
- Map `type` note→`document`, lab/imaging→`diagnostic_report`

Quarantine any row missing both patient_id and mrn, or with unparseable required date for clinical records.

- [ ] **Step 4: Add synthetic messy sample data**

`data/raw/ehr_export.json` — ≥4 patients, messy dates/genders, one intentional duplicate, one ID conflict pair, mixed document + diagnostic_report content (~30–50 records total across JSON+CSV for search demo).

`data/raw/scanned_notes.csv` — additional records overlapping one JSON patient + unique patients.

- [ ] **Step 5: Implement `run_ingestion` and make tests pass**

```python
def run_ingestion(json_path: Path, csv_path: Path, store: SQLiteStore) -> CleaningResult:
    raw_patients, raw_records = [], []
    # load both; quarantine bad rows into store + optional jsonl
    # normalize demographics + records
    # resolve conflicts, remap record patient_ids
    # dedupe records
    # persist audits
    return CleaningResult(patients=..., records=..., audits=...)
```

Run: `pytest tests/test_cleaning.py -v`  
Expected: PASS

- [ ] **Step 6: Commit Task 1**

```bash
git add backend/ingestion data/raw tests/test_cleaning.py
git commit -m "feat: ingest JSON/CSV EHR data with cleaning, audit, and quarantine"
```

---

### Task 2: FHIR R4 Normalization

**Files:**
- Create: `backend/fhir/mapper.py`, `validate.py`, `pipeline.py`, `__init__.py`
- Test: `tests/test_fhir.py`
- Modify: `backend/db/store.py` if bundle helpers incomplete

**Interfaces:**
- Consumes: `CleaningResult` / `PatientDemographics` / `ClinicalRecord`, `SQLiteStore.upsert_bundle`
- Produces:
  - `build_patient_bundle(patient: PatientDemographics, records: list[ClinicalRecord]) -> Bundle`
  - `validate_bundle(bundle) -> ValidationReport(valid: bool, errors: list[str])`
  - `run_fhir_pipeline(cleaning: CleaningResult, store: SQLiteStore) -> list[ValidationReport]`

- [ ] **Step 1: Write failing FHIR test**

```python
from backend.ingestion.models import PatientDemographics, ClinicalRecord
from backend.fhir.mapper import build_patient_bundle
from backend.fhir.validate import validate_bundle

def test_bundle_contains_patient_docref_and_diagnostic_report():
    patient = PatientDemographics(
        patient_id="p1", mrn="MRN100", name="Alex Rivera",
        dob="1985-04-12", gender="male",
    )
    records = [
        ClinicalRecord(
            record_id="d1", patient_id="p1", resource_kind="document",
            date="2024-02-01", title="ED Note", text="Chief concern: dyspnea",
        ),
        ClinicalRecord(
            record_id="lab1", patient_id="p1", resource_kind="diagnostic_report",
            date="2024-02-02", title="CBC", text="WBC elevated",
        ),
    ]
    bundle = build_patient_bundle(patient, records)
    types = {e.resource.resource_type for e in bundle.entry}
    assert types == {"Patient", "DocumentReference", "DiagnosticReport"}
    report = validate_bundle(bundle)
    assert report.valid is True
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `pytest tests/test_fhir.py::test_bundle_contains_patient_docref_and_diagnostic_report -v`  
Expected: FAIL

- [ ] **Step 3: Implement mapper + validator**

Use `fhir.resources.R4B` or `fhir.resources` R4 classes (`Patient`, `DocumentReference`, `DiagnosticReport`, `Bundle`, `Reference`, `CodeableConcept`, `Attachment` / `Narrative` as needed).

Mapping notes:
- Patient.id = `patient_id`; identifier MRN with system `urn:oid:ehr-mrn` (synthetic)
- DocumentReference.status=`current`; subject=`Patient/{id}`; date from record; content attachment `data` base64 of text OR `url` + put text in `description`/`content.attachment.title` — prefer storing clinical text in `DocumentReference.description` and `content[0].attachment.title` for simplicity if binary is heavy; also set `type.text` from title
- DiagnosticReport.status=`final`; code.text=title; conclusion=text; subject reference; effectiveDateTime=date
- Bundle.type=`collection`; fullUrl for each entry `urn:uuid:...` or `Patient/{id}` style consistent references
- Do **not** invent Encounter resources

`validate_bundle`: instantiate via fhir.resources parsing (`Bundle.model_validate(bundle.model_dump())` or round-trip JSON); catch `ValidationError`; also assert required resources present. Return `ValidationReport`.

- [ ] **Step 4: Persist via `run_fhir_pipeline`**

For each patient: build bundle → validate → `store.upsert_bundle(...)`. Write human-readable report lines to `data/processed/fhir_validation_report.txt` when using default paths (in pipeline accept optional `report_path`).

Invalid bundles still stored with `valid=0` but later search must skip them (`list_valid_patient_ids`).

- [ ] **Step 5: Pass tests + commit Task 2**

Run: `pytest tests/test_fhir.py -v`  
Expected: PASS

```bash
git add backend/fhir tests/test_fhir.py
git commit -m "feat: map cleaned records to validated FHIR R4 Bundles"
```

---

### Task 3: AI Clinical Summarization

**Files:**
- Create: `backend/summarize/hashing.py`, `prompts.py`, `providers.py`, `service.py`, `__init__.py`
- Test: `tests/test_summarize.py`

**Interfaces:**
- Consumes: patient records list, `SQLiteStore.get_summary` / `upsert_summary`, `Settings.anthropic_api_key`
- Produces:
  - `patient_content_hash(records: list[ClinicalRecord]) -> str`
  - `ClinicalSummary(summary_text, confidence, disclaimer, source, patient_id, content_hash)`
  - `summarize_patient(patient_id, records, store, settings) -> ClinicalSummary`

- [ ] **Step 1: Write failing tests**

```python
from backend.ingestion.models import ClinicalRecord
from backend.summarize.hashing import patient_content_hash
from backend.summarize.service import summarize_patient
from backend.config import Settings

def test_content_hash_includes_date():
    base = dict(patient_id="p1", resource_kind="document", title="Note", text="Same")
    r1 = ClinicalRecord(record_id="a", date="2024-01-01", **base)
    r2 = ClinicalRecord(record_id="b", date="2024-06-01", **base)
    assert patient_content_hash([r1]) != patient_content_hash([r1, r2])
    assert patient_content_hash([r1]) != patient_content_hash([r2])

def test_mock_summary_cached(store):
    records = [
        ClinicalRecord(
            record_id="d1", patient_id="p1", resource_kind="document",
            date="2024-02-01", title="ED Note", text="Dyspnea and hypoxia",
        )
    ]
    settings = Settings(anthropic_api_key=None)
    s1 = summarize_patient("p1", records, store, settings)
    s2 = summarize_patient("p1", records, store, settings)
    assert s1.source == "mock"
    assert "AI-generated" in s1.disclaimer or "not a clinical" in s1.disclaimer.lower()
    assert s1.summary_text == s2.summary_text
    assert len(s1.summary_text.split()) <= 200
```

- [ ] **Step 2: Run — expect FAIL**

Run: `pytest tests/test_summarize.py -v`  
Expected: FAIL

- [ ] **Step 3: Implement hashing, prompts, providers, service**

`patient_content_hash`:
```python
def patient_content_hash(records: list[ClinicalRecord]) -> str:
    parts = sorted(
        (r.date, r.resource_kind, r.title, r.text) for r in records
    )
    blob = "\n".join("|".join(p) for p in parts)
    return hashlib.sha256(blob.encode()).hexdigest()
```

`MockProvider.summarize(context: str) -> str` — deterministic template extracting first lines / keywords for chief concern, diagnoses, media, anomalies.

`ClaudeProvider.summarize(context: str) -> str` — Anthropic messages API; on failure raise; service retries once then falls back to mock with `source=mock`.

Disclaimer constant:
`This summary is AI-generated and is not a clinical decision or medical advice.`

Confidence: `high` if ≥2 records else `medium` if 1 else `low`.

- [ ] **Step 4: Pass tests + commit Task 3**

Run: `pytest tests/test_summarize.py -v`  
Expected: PASS

```bash
git add backend/summarize tests/test_summarize.py
git commit -m "feat: add Claude/mock clinical summaries with date-aware cache"
```

---

### Task 4: Semantic Search + API + Pipeline

**Files:**
- Create: `backend/search/embeddings.py`, `index.py`, `service.py`, `__init__.py`
- Create: `backend/api/schemas.py`, `pipeline.py`, `app.py`, `__init__.py`
- Test: `tests/test_search.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: valid bundles + summaries from store; `ClinicalRecord` fields for index docs
- Produces:
  - `ChromaIndex(persist_dir, embedding_model_name)`
  - `index.upsert(ids, documents, metadatas)`, `index.delete(ids)`, `index.query(text, n, where)`
  - `SearchRequest(query, resource_type=None, date_from=None, date_to=None)`
  - `search(req, index) -> list[SearchHit]` (max 5)
  - `run_full_pipeline(settings, store, index) -> dict` stats
  - FastAPI routes as in spec

- [ ] **Step 1: Write search + API tests**

`tests/test_search.py`:
```python
from backend.search.index import ChromaIndex
from backend.search.service import SearchRequest, search

def test_search_filters_by_resource_type(chroma_dir):
    idx = ChromaIndex(chroma_dir, model_name="sentence-transformers/all-MiniLM-L6-v2")
    idx.upsert(
        ids=["1", "2"],
        documents=["Elevated troponin concerning for MI", "Routine wellness visit note"],
        metadatas=[
            {"patient_id": "p1", "mrn": "M1", "patient_name": "A", "record_date": "2024-03-01",
             "resource_type": "diagnostic_report", "record_id": "r1", "summary_snippet": "cardiac"},
            {"patient_id": "p2", "mrn": "M2", "patient_name": "B", "record_date": "2024-03-01",
             "resource_type": "document", "record_id": "r2", "summary_snippet": "wellness"},
        ],
    )
    hits = search(SearchRequest(query="heart attack labs", resource_type="diagnostic_report"), idx)
    assert len(hits) <= 5
    assert all(h.resource_type == "diagnostic_report" for h in hits)
```

`tests/test_api.py`:
```python
from fastapi.testclient import TestClient
from backend.api.app import create_app

def test_search_requires_query(tmp_path, monkeypatch):
    # create_app should accept dependency overrides / settings with tmp paths
    app = create_app(store_path=tmp_path / "t.db", chroma_dir=tmp_path / "c")
    client = TestClient(app)
    r = client.post("/search", json={"query": ""})
    assert r.status_code == 400
```

- [ ] **Step 2: Run — expect FAIL**

Run: `pytest tests/test_search.py tests/test_api.py -v`  
Expected: FAIL

- [ ] **Step 3: Implement Chroma index + search service**

- Lazy-load SentenceTransformer once on `ChromaIndex`
- Metadata values must be Chroma-safe (str/int/float/bool)
- Filters: build `where` clause for `resource_type`; apply date range in Python post-filter if Chroma where is awkward for ranges
- Similarity: return `score` as `1 - distance` or cosine similarity depending on Chroma config; document choice in README
- Re-index helper used by pipeline:
```python
def sync_embeddings(store, index, patient_id, patient_name, mrn, records, summary_snippet):
    current_ids = {r.record_id for r in records}
    # delete indexed ids for this patient that disappeared
    # for each record: hash title+text+date; if changed, delete then upsert
    # also upsert one summary doc id f"summary:{patient_id}" with resource_type "summary"
```

Only index patients with `valid` bundles.

- [ ] **Step 4: Implement `run_full_pipeline` + FastAPI app**

`POST /pipeline/run` → ingest default raw files → fhir → summarize each valid patient → sync embeddings → return counts.

`POST /search` body model:
```python
class SearchBody(BaseModel):
    query: str
    resource_type: str | None = None
    date_from: str | None = None
    date_to: str | None = None
```

`GET /patients/{patient_id}` → summary row + list of resource stubs from bundle JSON.

`GET /health` → `{"status": "ok"}`

Mount `frontend/` at `/`.

Factory `create_app(store_path=None, chroma_dir=None)` for tests.

- [ ] **Step 5: Pass tests + commit Task 4**

Run: `pytest tests/test_search.py tests/test_api.py -v`  
Expected: PASS (first search test may download model — allow time)

```bash
git add backend/search backend/api tests/test_search.py tests/test_api.py
git commit -m "feat: semantic search with ChromaDB and FastAPI endpoints"
```

---

### Task 5: Frontend Search & Summary UI + Docs

**Files:**
- Create: `frontend/index.html`, `frontend/app.js`, `frontend/styles.css`
- Create: `README.md`, `WRITEUP.md`
- Modify: `backend/api/app.py` static files if needed

**Interfaces:**
- Consumes: `POST /search`, `GET /patients/{id}`, `POST /pipeline/run`
- Produces: accessible clinician UI

- [ ] **Step 1: Build HTML shell**

`frontend/index.html`:
- Tailwind CDN
- Landmark regions: header with product name **EHR Media Intelligence**, main search, results, dialog/drawer
- Controls: search input (`aria-label="Search clinical records"`), resource type `<select>`, date_from/date_to inputs, Submit button
- Results list `role="list"`; empty state region; loading indicator `aria-live="polite"`
- Modal/drawer: `role="dialog"` `aria-modal="true"` with focus trap basics (Esc closes, focus moves to dialog)

Visual direction: cool slate + teal clinical accents, subtle gradient mesh background, Source Serif / IBM Plex Sans via Google Fonts — not purple glow.

- [ ] **Step 2: Implement `app.js`**

- Debounced or explicit search button calling `POST /search` with JSON body
- Render cards: name/MRN, date, badge for resource_type, score (2 decimals), summary snippet
- Click/Enter on card → `GET /patients/{id}` → fill drawer
- "Run pipeline" button for first-time demo (calls `/pipeline/run`, shows status)
- Keyboard: arrow keys move `aria-selected` among results; Enter opens drawer

- [ ] **Step 3: Manual smoke check**

```bash
source .venv/bin/activate
uvicorn backend.api.app:app --reload --port 8000
# POST /pipeline/run once, then open http://127.0.0.1:8000/
```

Verify search, filters, drawer, empty/loading states.

- [ ] **Step 4: Write README + WRITEUP**

README: setup (venv, pip, `.env`), run pipeline, run server, run pytest, design decisions, architecture diagram (brief).

WRITEUP (≤1 page): tradeoffs (Chroma vs FAISS, Claude+mock, Vanilla JS), improvements with more time, FHIR concepts researched (Bundle, DocumentReference vs DiagnosticReport), how summary quality was validated (manual review of mock + spot-check Claude if key present; length constraint checks in tests).

- [ ] **Step 5: Full pytest + commit Task 5**

Run: `pytest -v`  
Expected: all PASS

```bash
git add frontend README.md WRITEUP.md
git commit -m "feat: clinician search UI with Tailwind and submission docs"
```

---

## Self-Review (plan vs spec)

| Spec requirement | Task |
|------------------|------|
| JSON + CSV ingest, cleaning, audit, ≥3 tests | Task 1 |
| Quarantine SQLite (+ optional jsonl) | Task 0 schema + Task 1 |
| FHIR Patient/DocRef/DiagnosticReport Bundle + validation report + SQLite | Task 2 |
| Claude + mock, ≤200 words, disclaimer, date-aware cache | Task 3 |
| Embeddings + Chroma, POST /search body filters, top-5, re-index replace | Task 4 |
| FastAPI pipeline/search/patients/health | Task 4 |
| Vanilla JS + Tailwind UI, a11y, filters, drawer | Task 5 |
| Temp-dir test isolation | Task 0 conftest |
| README + write-up + .env.example | Task 0 + 5 |
| Idempotent re-run story | Tasks 1–4 |

No intentional TBDs. Types align: `ClinicalRecord` / `patient_content_hash` / `SearchRequest` used consistently across tasks.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-11-ehr-media-intelligence.md`.

**Two execution options:**

1. **Subagent-Driven (recommended)** — fresh subagent per task, review between tasks  
2. **Inline Execution** — execute tasks in this session with checkpoints  

Which approach?
