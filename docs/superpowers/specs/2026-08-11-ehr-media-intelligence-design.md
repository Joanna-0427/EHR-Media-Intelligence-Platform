# EHR Media Intelligence Platform — Design Spec

**Date:** 2026-08-11  
**Source:** NYCEDC / Onye 2026 AI Full-stack Internship Assessment  
**Status:** Approved for implementation planning

## Goal

Build an AI-powered pipeline that ingests messy synthetic EHR media records, cleans and normalizes them to HL7 FHIR R4, generates clinical summaries via Claude (with offline mock fallback), and exposes a clinician-facing semantic search UI.

## Constraints & Choices

| Decision | Choice |
|----------|--------|
| Architecture | Modular pipeline + thin FastAPI (Approach A) |
| LLM | Anthropic Claude API + deterministic mock fallback |
| Frontend | Vanilla JS + Tailwind CSS |
| Vector store | ChromaDB |
| Embeddings | `sentence-transformers` `all-MiniLM-L6-v2` |
| Persistence | SQLite (bundles, summary cache, audit) + ChromaDB (embeddings) |
| Data | Synthetic only — no real patient data |

## Architecture

```
data/raw/              Synthetic messy JSON + CSV inputs
data/processed/        Cleaned intermediate artifacts (optional)
data/store/            SQLite DB (bundles, summaries, audits)
data/chroma/           ChromaDB persistence
backend/
  ingestion/           Clean → CanonicalRecord + AuditLog
  fhir/                Map → validate → Bundle → SQLite
  summarize/           Claude or mock → cache in SQLite
  search/              Embed + Chroma query
  api/                 FastAPI routes + static frontend mount
frontend/              HTML/JS + Tailwind
tests/                 pytest
```

**Data flow:** raw ingest → clean/validate → FHIR Bundle (SQLite) → summarize (cache) → embed (Chroma) → `POST /search` → UI.

## Components

### 1. Ingestion & Cleaning

**Inputs (minimum two formats):**
- JSON: simulated EHR export (patients + media records)
- CSV / plain-text-style rows: scanned notes, lab results

**Canonical models (Pydantic v2):**
- `PatientDemographics`: `patient_id`, `mrn`, `name`, `dob` (ISO date), `gender` (`male` | `female` | `other` | `unknown`)
- `ClinicalRecord`: `record_id`, `patient_id`, `resource_kind` (`document` | `diagnostic_report`), `date`, `title`, `text`, optional `code` / `category`
- `AuditEntry`: `record_id`, `field`, `old_value`, `new_value`, `reason`
- `CleaningResult`: cleaned patients/records + audit log

**Cleaning rules:**
1. Normalize dates from common formats (`MM/DD/YYYY`, `YYYY-MM-DD`, `Mon D YYYY`, etc.) to ISO `YYYY-MM-DD`
2. Normalize gender codes and MRN formatting to a canonical form
3. Deduplicate by `(mrn or patient_id, date, content hash of title+text)`
4. Resolve conflicting patient identifiers for the same name + DOB (prefer non-empty MRN; always audit)
5. Missing non-critical fields: fill with explicit defaults or `unknown` where FHIR requires a value; quarantine rows that cannot be mapped
6. Quarantined rows are persisted to a SQLite `quarantine` table (and optionally mirrored to `data/processed/quarantine.jsonl`) with `reason`, `source_format`, `raw_payload`, and timestamp — retrievable for debugging, not indexed for search

**Output:** validated intermediate representation + per-record audit log.

**Tests:** at least three unit tests covering date normalization, deduplication, and identifier conflict resolution.

### 2. FHIR R4 Normalization

**Library:** `fhir.resources` for schema validation.

**Resource mapping (minimum):**
- `Patient` ← demographics
- `DocumentReference` ← notes / scanned documents (`resource_kind=document`)
- `DiagnosticReport` ← labs / imaging-style reports (`resource_kind=diagnostic_report`)

**Bundle rules:**
- One FHIR Bundle (`type: collection`) per patient
- Correct `subject` references to the Patient resource
- Encounter references included when encounter data is available in source; otherwise omit (do not invent encounters)
- Validate every Bundle against FHIR R4; write a clear validation report (pass/fail + errors)
- Persist valid Bundle JSON in SQLite for downstream retrieval
- Invalid bundles are stored with validation status but **not** indexed for search until fixed

### 3. AI Clinical Summarization

**Provider:** Anthropic Claude when `ANTHROPIC_API_KEY` is set; otherwise deterministic mock.

**Summary requirements:**
- ≤ 200 words
- Sections: chief concern, key diagnoses, recent media records (imaging, labs), flagged anomalies
- Fields: `summary_text`, `confidence`, `disclaimer` (AI-generated; not a clinical decision), `source` (`claude` | `mock`)

**Caching:** SQLite table keyed by `patient_id + content_hash`. The `content_hash` fingerprints the patient’s full clinical payload as an ordered set of `(date, resource_kind, title, text)` for every document/report in the Bundle — not text alone. Same title/text on different dates therefore produces a different hash (consistent with dedup treating those rows as distinct), so a cache hit never reuses a summary that describes a different timeline. Re-runs skip the API when the key matches.

**Failure behavior:** one retry on transient Claude errors, then fall back to mock and set `source=mock` with a note in the response metadata.

**Prompt engineering:** system/user prompts constrain length, require structured headings, and forbid invented diagnoses not supported by input text.

### 4. Semantic Search

**Indexing:** embed FHIR document/report text and AI summaries with `all-MiniLM-L6-v2`; store vectors + metadata in ChromaDB under `data/chroma/`.

**Metadata per embedding:** `patient_id`, `mrn`, `patient_name`, `record_date`, `resource_type`, `record_id`, `summary_snippet`.

**API:** `POST /search` — all parameters in the request body (no query-string filters):
```json
{
  "query": "chest pain",
  "resource_type": "diagnostic_report",
  "date_from": "2026-01-01",
  "date_to": "2026-06-01"
}
```
- `resource_type`, `date_from`, and `date_to` are optional
- Response: top 5 matches with relevance scores and display fields
- Empty or missing `query` → HTTP 400
- Performance target: under 2 seconds for ~50 records (warm embedding model)

**Re-indexing:** on pipeline re-run, for any `record_id` whose content hash changed (or was removed), delete/replace the corresponding Chroma embeddings before writing new vectors so the index never retains stale text.

### 5. FastAPI Surface

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/pipeline/run` | Run ingest → FHIR → summarize → index. Re-runs are idempotent: cleaning dedupes by `(patient key, date, title+text hash)`, summaries are cache-keyed by `patient_id + hash(ordered (date, resource_kind, title, text) tuples)`, and Chroma embeddings for changed/removed `record_id`s are deleted then replaced |
| `POST` | `/search` | Semantic search (filters in body) |
| `GET` | `/patients/{patient_id}` | Full AI summary + linked FHIR resource list |
| `GET` | `/health` | Liveness |

Static frontend served from FastAPI (or mounted `frontend/`).

### 6. Frontend UI

- Search bar calling `POST /search`; ranked results in real time
- Result cards: patient name/MRN, record date, resource-type badge, relevance score, AI summary snippet
- Filters: resource type dropdown, date range picker
- Patient detail drawer/modal: full AI summary + linked FHIR resources
- Loading states, empty-state messaging
- Accessible markup: ARIA labels, keyboard navigation for search and results
- Responsive layout; clinical-clean visual direction (avoid generic purple/glow AI aesthetics)

## Error Handling

| Layer | Behavior |
|-------|----------|
| Ingestion | Quarantine unrecoverable rows to SQLite `quarantine` (+ optional `quarantine.jsonl`); continue batch; full audit trail |
| FHIR | Validation report; invalid bundles not searchable |
| Summarize | Retry once → mock fallback |
| Search | 400 on empty query; empty list on no hits |
| API | Structured JSON errors with clear messages |

## Testing Strategy

- Unit tests for cleaning edge cases (≥3)
- FHIR mapping/validation smoke tests on sample cleaned records
- Summarizer tests against mock provider (no network required)
- Search filter tests with a small fixture index where practical
- **Isolation:** tests must use temp-dir fixtures for SQLite and ChromaDB paths — never the real `data/store/` or `data/chroma/` used by local demos
- All tests runnable via `pytest`

## Deliverables Alignment

- Clean commit history: one commit per major task (1–5) plus initial scaffold/docs as needed
- `README.md` with setup, design decisions, how to run pipeline + UI
- `requirements.txt` or `pyproject.toml`
- Short write-up (≤1 page): tradeoffs, future improvements, FHIR concepts researched, how summary quality was validated
- `.env.example` for `ANTHROPIC_API_KEY`
- Public GitHub repo (created by user/submission process); no secrets committed

## Out of Scope

- Real EHR / Epic integration
- Authentication / RBAC
- Production deployment / HIPAA compliance program
- Encounter-heavy workflows beyond optional references when present
- Multi-tenant or multi-hospital configurations

## Success Criteria

1. Pipeline ingests JSON + CSV, produces audited cleaned records
2. Valid FHIR R4 Bundles for Patient, DocumentReference, DiagnosticReport stored locally
3. Summaries generated (Claude or mock), cached, with disclaimer
4. `POST /search` returns top-5 with filters and scores
5. Tailwind UI supports search, filters, result cards, and patient detail drawer
6. `pytest` passes including ≥3 cleaning edge cases
