# Task 4 Report: Semantic Search + API + Pipeline

## Status

Complete.

## Commit

- `9a5c959` — `feat: semantic search with ChromaDB and FastAPI endpoints`

## Implementation

- `backend/search/embeddings.py` — `EmbeddingModel` lazily loads the
  `sentence-transformers/all-MiniLM-L6-v2` model on first use.
- `backend/search/index.py` — `ChromaIndex(persist_dir, model_name)` wraps a
  Chroma `PersistentClient` collection (`hnsw:space=cosine`) with
  `upsert`/`delete`/`query`/`get_ids`. Score is reported as `1 - cosine_distance`.
- `backend/search/service.py` — `SearchRequest`/`SearchHit` models, `search()`
  (raises `ValueError` on empty/whitespace query; filters by `resource_type`
  via Chroma `where`, then post-filters `date_from`/`date_to` in Python with
  an overfetch buffer, capped to 5 results), and `sync_embeddings()` which
  fingerprints each record's `(title, text, date)`, deletes stale/changed
  `record_id`s (via `store.get_indexed_hash`/`set_indexed_hash`/`delete_indexed`
  and `index.get_ids(where={"patient_id": ...})` to find removed records),
  then upserts current records plus one `summary:{patient_id}` doc.
- `backend/api/pipeline.py` — `run_full_pipeline(settings, store, index)` runs
  ingest → FHIR → summarize → `sync_embeddings`, restricted to patients whose
  bundle validated (`report.valid`), and writes the FHIR validation report
  under the given `settings.processed_dir` (not a global default) for test
  isolation. Returns ingestion/validation/summary/index counts.
- `backend/api/app.py` — `create_app(store_path=None, chroma_dir=None)` builds
  a `Settings` copy with those overrides, wires `SQLiteStore` + `ChromaIndex`
  onto `app.state`, and exposes `GET /health`, `POST /pipeline/run`,
  `POST /search` (400 on empty/whitespace query), `GET /patients/{id}`
  (bundle resource stubs + latest cached summary, 404 if unknown). Mounts
  `frontend/` at `/` via `StaticFiles`, auto-creating a minimal placeholder
  `index.html` if the directory is empty so the app starts before Task 5.
- `backend/db/store.py` — added `get_latest_summary(patient_id)` to support
  the patient-detail endpoint (existing `get_summary` requires a content
  hash, which the API doesn't have).

## Verification

- TDD red: `pytest tests/test_search.py tests/test_api.py` failed at
  collection (`ModuleNotFoundError: backend.search` / `backend.api`).
- Focused (offline, cached model): `HF_HUB_OFFLINE=1 .venv/bin/pytest
  tests/test_search.py tests/test_api.py -v` — 12 passed.
- Full: `HF_HUB_OFFLINE=1 .venv/bin/pytest -v` — 39 passed.
- IDE diagnostics: no linter errors in changed/new files.
- Verified no test pollution of real `data/store/`, `data/chroma/`, or
  `data/processed/` (git status clean aside from intended new files).
- Model download: pre-warmed `all-MiniLM-L6-v2` into the local HF cache once
  (network + full filesystem permission required for the first download);
  used `HF_HUB_OFFLINE=1` for subsequent local test runs so the sandbox's
  network allowlist doesn't cause `httpx.ProxyError` on the hub's
  revision-check call. Not required in a normal (non-sandboxed) environment.

## Concerns

- The sandboxed shell's `ANTHROPIC_API_KEY` happens to be set in this
  environment; `tests/test_api.py`'s pipeline test explicitly
  `monkeypatch.delenv`s it so the full-pipeline test stays deterministic and
  offline (falls back to the mock summarizer) rather than depending on a
  real Claude call.
- `frontend/index.html` is an intentionally minimal placeholder per the
  brief; Task 5 should replace it with the real Tailwind UI.

## Medium Finding Fix: Invalid Patient Retraction

- `backend/search/service.py` now provides
  `retract_invalid_patient_embeddings()`, which uses the existing Chroma
  `patient_id` metadata to find records and summaries outside the current valid
  patient set, deletes those embeddings, and removes their `indexed_records`
  rows.
- `backend/api/pipeline.py` invokes retraction immediately after FHIR
  validation determines the current valid patient IDs, before indexing the
  valid patients.
- `tests/test_search.py` covers indexing a valid patient, marking the stored
  bundle invalid, retracting against the store's valid-patient set, and
  verifying that the record and summary disappear from Chroma, SQLite tracking,
  and search results.

### Verification

- TDD red: focused regression test failed with
  `invalid-patient retraction helper is missing`.
- `HF_HUB_OFFLINE=1 .venv/bin/pytest tests/test_search.py tests/test_api.py -v`
  — 13 passed.
- `HF_HUB_OFFLINE=1 .venv/bin/pytest -v` — 40 passed.
- IDE diagnostics: no linter errors in the changed Python files.

## Important Finding Fixes

- `sync_embeddings()` now deletes/upserts each changed record independently
  and persists its indexed hash only after that record's Chroma operations
  succeed. Stale hash rows are likewise removed only after Chroma deletion.
- Date-bounded searches now request up to 50 candidates (or 10 times the
  requested top-k), capped by the collection count, before applying date
  filters and returning the top five.
- `SearchBody.query` now defaults to `""`, routing both omitted and empty query
  values through the endpoint's HTTP 400 validation instead of schema-level
  HTTP 422 handling.
- Added regressions for failed Chroma upserts leaving hashes unchanged,
  date-filter candidate overfetching, and an omitted API query field.

### Verification

- TDD red: the three focused regressions failed with the previous behavior
  (30 candidates requested, hash persisted after failed upsert, and HTTP 422).
- `HF_HUB_OFFLINE=1 .venv/bin/pytest tests/test_search.py tests/test_api.py -v`
  — 16 passed.
- IDE diagnostics: no linter errors in the changed Python files.

## Important Finding Fix: Date Filter Full Collection Fetch

- Date-bounded searches now request `n_results` equal to the full applicable
  collection size via `ChromaIndex.count(where=...)`, or the count of docs
  matching `resource_type` when that filter is present, instead of a hard cap
  of 50. Python date filtering still runs on the full candidate set before
  returning the top five.
- `ChromaIndex.count()` accepts an optional `where` clause (uses
  `get_ids(where=...)` length when filtered, otherwise `collection.count()`).
- Regressions cover full-collection `n_results` (70-doc fake index),
  resource-type-scoped counts, and a 60-doc Chroma integration where in-range
  docs ranked below position 50 still surface after date filtering.

### Verification

- TDD red: date-filter tests failed with the previous 50-candidate cap.
- `HF_HUB_OFFLINE=1 .venv/bin/pytest tests/test_search.py tests/test_api.py -v`
  — 18 passed.
- IDE diagnostics: no linter errors in the changed Python files.

## Important Finding Fix: Removal Path Hash Order

- `sync_embeddings()` stale-record removal now clears the SQLite indexed hash
  (`store.delete_indexed`) before deleting from Chroma. If Chroma deletion fails
  afterward, the next sync run sees no hash and re-upserts instead of permanently
  skipping a record whose embedding was removed.
- The changed-content path is unchanged: Chroma delete/upsert still completes
  before `set_indexed_hash`.
- Regression: `test_sync_embeddings_clears_hash_before_chroma_delete_on_removal`
  uses fakes to assert call order (`store_delete` then `chroma_delete`) and that
  the hash is cleared even when Chroma delete raises.

### Verification

- `HF_HUB_OFFLINE=1 .venv/bin/pytest tests/test_search.py -v` — 12 passed.
- IDE diagnostics: no linter errors in the changed Python files.

## Important Finding Fix: Indexed Metadata Fingerprint

- `sync_embeddings()` record fingerprints now include `date`, `resource_kind`,
  `title`, `text`, `patient_name`, `mrn`, and `patient_id` so searchable/display
  metadata changes trigger delete+upsert even when the embedded document text is
  unchanged.
- Summary fingerprints now also include `patient_name`, `mrn`, and `patient_id`
  so patient identity corrections re-index the summary metadata.
- Regression: `test_sync_embeddings_reindexes_when_resource_kind_changes` indexes
  a record as `document`, re-syncs with the same title/text/date as
  `diagnostic_report`, and verifies Chroma metadata `resource_type` updates and
  resource-type search filters reflect the change.

### Verification

- TDD red: regression failed before fingerprint included `resource_kind`.
- `HF_HUB_OFFLINE=1 .venv/bin/pytest tests/test_search.py -v` — 13 passed.
- IDE diagnostics: no linter errors in the changed Python files.

## Important Finding Fix: Summary Latest-Date Fingerprint

- `sync_embeddings()` summary fingerprints now include `latest_date` (max record
  date) alongside `summary_snippet`, `patient_name`, `mrn`, and `patient_id`.
  A date-only change on underlying records therefore triggers summary delete+upsert
  even when the summary text is unchanged, keeping Chroma `record_date` metadata
  in sync for date-bounded search and display.
- Regression: `test_sync_embeddings_reindexes_summary_when_latest_date_changes`
  indexes a summary with record date `2023-01-01`, re-syncs after changing the
  record date to `2024-01-01` with the same summary text, and verifies summary
  metadata `record_date` updates to `2024-01-01`.

### Verification

- TDD red: regression failed before summary fingerprint included `latest_date`.
- `HF_HUB_OFFLINE=1 .venv/bin/pytest tests/test_search.py -v` — 14 passed.
- IDE diagnostics: no linter errors in the changed Python files.
