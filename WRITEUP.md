# Write-up

## Tradeoffs

**Chroma vs FAISS.** Chroma was chosen over FAISS because it ships
persistence, metadata storage/filtering, and upsert/delete semantics
together, which matched the spec's "re-run must replace stale embeddings"
requirement directly. FAISS is faster at very large scale but would have
required a hand-rolled SQLite sidecar for metadata and manual index
rebuilds on delete — more moving parts than this project's data volume
(dozens of records) justifies. The collection is configured with
`hnsw:space="cosine"`, and every `/search` hit reports `score = 1 -
cosine_distance` (1.0 = identical, 0.0 = orthogonal); this is documented in
the README rather than assumed.

**Claude + mock fallback.** `summarize_patient` tries `ClaudeProvider`
twice (only if `ANTHROPIC_API_KEY` is set) and falls back to a
deterministic `MockProvider` on any exception, tagging the result's
`source` field accordingly. This keeps the pipeline, tests, and grading
fully reproducible offline while still exercising the real integration
path when a key is present. Summaries are capped to 200 words and cached
in SQLite by `patient_id + sha256(sorted (date, kind, title, text))`, so
identical record sets never re-trigger a paid API call.

**Vanilla JS + Tailwind CDN.** No bundler, no framework, no `node_modules`.
For a UI this size (one search form, a result list, one drawer) a
framework would add build tooling without a corresponding gain in
maintainability. The tradeoff is that state management is manual (a
handful of module-level variables in `app.js`) — acceptable here, but it
would not scale past a few more views without adopting some structure
(e.g. a tiny state store or web components).

## FHIR concepts researched

- **Bundle** (`type: "collection"`) is used purely as a container for one
  patient's resources per run; `type: "transaction"`/`"batch"` were
  considered but add semantics (server-side processing directives) this
  read-mostly demo doesn't need.
- **DocumentReference vs DiagnosticReport**: `DocumentReference` models
  unstructured clinical notes (chief-concern narratives, consult notes) —
  the clinical text lives in `description`/`content[].attachment.title`
  rather than a base64 `Attachment.data`, since these are synthetic plain-
  text notes, not scanned binaries. `DiagnosticReport` models
  structured/orderable results (labs, imaging reads) — `code.text` holds
  the test/study name and `conclusion` holds the interpretive text.
  `Encounter` was intentionally not modeled, per the plan's constraint,
  since the source data has no visit-level structure to map faithfully.
- Both resource types carry `subject: {reference: "Patient/{id}"}` so the
  bundle is internally consistent without inventing a resolvable base URL.

## Summary quality validation

- **Automated**: `tests/test_summarize.py` asserts the mock path is
  deterministic and cacheable, includes the required AI disclaimer, and
  stays within the 200-word cap; `backend/summarize/service.py` enforces
  the cap unconditionally (`" ".join(text.split()[:200])`) so this holds
  for Claude output too, not just the mock.
- **Manual**: ran `POST /pipeline/run` against the synthetic dataset and
  read every mock summary produced for the 6 valid patients via
  `GET /patients/{id}`, confirming each surfaces the patient's actual
  chief concern/finding rather than boilerplate.
- **Claude spot-check**: not exercised in this environment (no
  `ANTHROPIC_API_KEY` configured for the assessment run); the fallback
  path guarantees the demo still produces clinically-grounded (if
  templated) summaries without it. Anyone with a key can set
  `ANTHROPIC_API_KEY` in `.env` and re-run the pipeline to compare Claude's
  narrative summaries against the mock's extractive ones for the same
  patients.

## What I'd improve with more time

- Debounced live search-as-you-type instead of an explicit submit, plus a
  small client-side result cache keyed by the request body.
- Highlight matched terms in result snippets and drawer text.
- Pagination/"load more" once result sets exceed the current top-5 cap.
- Streaming Claude responses in the drawer instead of a single blocking
  call, with a visible per-summary "regenerate" action.
- A proper focus-trap + `inert` on the rest of the page while the drawer
  is open, rather than a `Tab`-key-only trap.
