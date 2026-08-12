# Write-up

## Tradeoffs

**Chroma vs FAISS.** Chroma provides persistence, metadata filtering, and
upsert/delete operations, directly supporting the requirement to replace
stale embeddings on reruns. FAISS may be faster at large scale, but this
small dataset would also need a metadata sidecar and manual delete/rebuild
logic. The collection uses cosine distance; API scores are reported as
`1 - cosine_distance`.

**Claude with deterministic fallback.** When configured,
`summarize_patient` retries Claude once, then falls back to a deterministic
mock and records the provider in `source`. This keeps tests and the demo
reproducible offline. Summaries are capped at 200 words and cached by
patient plus a hash of sorted record content, preventing repeated paid
calls for unchanged data.

**Vanilla JS + Tailwind CDN.** One search form, result list, and detail
drawer did not justify a framework or build pipeline. The cost is manual
DOM and state management; a larger UI should adopt components and
structured state. The CDN also means styling requires browser network
access.

## FHIR concepts researched

Each patient is represented by a `Bundle` of type `collection`: it is a
container, not a transaction request. `DocumentReference` represents
unstructured notes, while `DiagnosticReport` represents labs and imaging
with the interpretation in `conclusion`. Both reference
`Patient/{id}` through `subject`. I omitted `Encounter` because the source
has no trustworthy visit-level structure; inventing it would imply clinical
relationships absent from the data.

## Validation and next steps

Automated tests verify deterministic mock output, caching, the disclaimer,
and the 200-word limit, which is enforced after either provider returns.
I also ran the pipeline over the synthetic dataset and reviewed all six
valid-patient mock summaries to confirm they surfaced patient-specific
concerns or findings. Claude was not spot-checked because no API key was
available.

With more time, I would add paginated results, matched-term highlighting,
client-side request caching, and comparative evaluation of Claude summaries
against source records. For production, I would also make the background
content inert while the modal drawer is open.
