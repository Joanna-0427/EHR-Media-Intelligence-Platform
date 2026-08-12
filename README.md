# EHR Media Intelligence

A small full-stack platform that ingests messy synthetic EHR exports (JSON +
CSV), cleans and deduplicates them, maps patients/records to validated
**FHIR R4** bundles, generates AI-assisted clinical summaries (Claude, with a
deterministic mock fallback), indexes everything for semantic search with
**ChromaDB**, and serves it all through a **FastAPI** backend and a
**Vanilla JS + Tailwind** clinician search UI.

> All data is synthetic. No real patient PHI is used anywhere in this
> repository.

## Architecture

```
data/raw/*.json,*.csv
        │
        ▼
┌────────────────┐   ┌──────────────┐   ┌───────────────────┐   ┌─────────────────┐
│  ingestion     │──▶│  fhir        │──▶│  summarize         │──▶│  search          │
│  load/clean/   │   │  map to      │   │  Claude or mock,   │   │  ChromaDB        │
│  dedupe/       │   │  Patient /   │   │  ≤200 words,       │   │  embeddings,     │
│  quarantine    │   │  DocRef /    │   │  cached by content  │   │  top-5 results,  │
│                │   │  DiagReport  │   │  hash               │   │  date/type filter │
└────────────────┘   └──────────────┘   └───────────────────┘   └─────────────────┘
        │                    │                    │                       │
        └────────────────────┴──────────┬─────────┴───────────────────────┘
                                         ▼
                                 SQLite (backend/db)
                          bundles · summaries · quarantine
                          audit log · indexed-record hashes
                                         │
                                         ▼
                          FastAPI (backend/api/app.py)
              GET /health · POST /pipeline/run · POST /search
                       GET /patients/{id} · static frontend/
                                         │
                                         ▼
                     frontend/ (Vanilla JS + Tailwind CDN)
              search + filters · result cards · patient drawer
```

Each stage is a standalone package under `backend/` so it can be tested in
isolation (`tests/test_cleaning.py`, `test_fhir.py`, `test_summarize.py`,
`test_search.py`, `test_api.py`). Pipeline orchestration (`backend/api/pipeline.py`)
wires the stages together and is idempotent: re-running it re-cleans the raw
files, re-validates bundles, and re-syncs embeddings by content hash so
unchanged records are not re-embedded and removed records are retracted from
the index.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # optional: add ANTHROPIC_API_KEY to use Claude instead of the mock summarizer
```

`.env` variables:

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Enables real Claude summaries; omit to always use the deterministic mock provider | unset |
| `ANTHROPIC_MODEL` | Claude model id | `claude-3-5-haiku-latest` |

## Run the pipeline + server

```bash
source .venv/bin/activate
uvicorn backend.api.app:app --reload --port 8000
```

`backend/api/app.py` does not expose a module-level `app`; the module provides
a `create_app()` factory used by `uvicorn`'s factory mode and by tests. To run
it directly:

```bash
python -c "import uvicorn; from backend.api.app import create_app; uvicorn.run(create_app(), port=8000)"
```

Then, once the server is up, seed the database and vector index for the demo
(first run downloads the `all-MiniLM-L6-v2` embedding model, so allow a
minute):

```bash
curl -X POST http://127.0.0.1:8000/pipeline/run
```

or click **Run pipeline** in the UI header. Open **http://127.0.0.1:8000/**
to search.

## API

| Route | Method | Body / Params | Description |
|---|---|---|---|
| `/health` | GET | — | Liveness check |
| `/pipeline/run` | POST | — | Ingest → FHIR → summarize → re-index (idempotent) |
| `/search` | POST | `{query, resource_type?, date_from?, date_to?}` | Top-5 semantic search hits |
| `/patients/{id}` | GET | — | Bundle resource stubs + latest cached summary |

### Search scoring

`POST /search` embeds the query with the same `all-MiniLM-L6-v2` model used to
index records, queries a Chroma collection configured with
`hnsw:space="cosine"`, and reports each hit's `score` as
**`1 - cosine_distance`** — so `1.0` is an exact semantic match and `0.0` is
orthogonal/unrelated. `resource_type` filters use Chroma's `where` clause;
`date_from`/`date_to` are applied as a post-filter in Python (Chroma's range
operators on string dates are awkward to combine reliably with a `where`
equality filter), so date-bounded queries overfetch the full matching
collection before ranking and truncating to 5 results.

## Run tests

```bash
pytest -v
```

All suites use `tmp_path`-backed SQLite and Chroma fixtures (`tests/conftest.py`)
so tests never touch `data/store/` or `data/chroma/`.

## Frontend

`frontend/index.html` + `app.js` + `styles.css` — no build step, no
frameworks. Tailwind is loaded via the CDN Play script with a small custom
theme (slate/teal, IBM Plex Sans + Source Serif 4) layered on top by
`styles.css`. `backend/api/app.py` mounts the `frontend/` directory at `/`
via `StaticFiles(html=True)`.

Accessibility notes:

- Search input has `aria-label="Search clinical records"`; results use
  `role="list"` / `role="listitem"` with a roving `tabindex` and
  `aria-selected`.
- Arrow Up/Down move selection across result cards; Enter/Space opens the
  patient drawer for the focused or clicked card.
- The patient drawer is a `role="dialog"` `aria-modal="true"` panel with a
  basic focus trap (`Tab`/`Shift+Tab` wrap inside the dialog), `Escape`
  closes it, and focus returns to the element that opened it.
- The loading indicator and pipeline-run status are `aria-live="polite"`
  regions so screen readers announce state changes without moving focus.

## Design decisions

- **Chroma vs FAISS** — Chroma bundles persistence, metadata filtering, and a
  simple upsert/delete API out of the box, which matched the idempotent
  re-index requirement better than hand-rolling FAISS + a metadata sidecar
  for a project this size.
- **Claude + mock fallback** — `summarize_patient` tries Claude twice (if
  `ANTHROPIC_API_KEY` is set) and falls back to a deterministic mock
  summarizer on any failure, so the demo and tests work fully offline.
  Summaries are cached in SQLite by `patient_id + content_hash` so
  unchanged records never re-trigger a Claude call.
- **Vanilla JS UI** — no framework/build step keeps the assessment's surface
  area small and the UI trivially inspectable; state is a handful of module
  variables plus direct DOM updates.
- **Invalid bundles are not searchable** — `run_full_pipeline` only summarizes
  and indexes patients whose FHIR bundle passed validation; patients that
  become invalid on a re-run have their embeddings retracted.

See [`WRITEUP.md`](./WRITEUP.md) for tradeoffs, validation approach, and
possible improvements.
