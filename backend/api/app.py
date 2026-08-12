"""FastAPI application: pipeline trigger, semantic search, patient detail.

Importing this module must never touch disk (no real ``data/store`` or
``data/chroma`` writes). The module-level ``app`` used by
``uvicorn backend.api.app:app`` is therefore built lazily on first access via
module ``__getattr__`` (PEP 562) instead of at import time.
"""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from backend.api.pipeline import run_full_pipeline
from backend.api.schemas import SearchBody
from backend.config import Settings
from backend.db.store import SQLiteStore
from backend.search.index import ChromaIndex
from backend.search.service import SearchRequest, search


def create_app(
    store_path: Path | None = None, chroma_dir: Path | None = None
) -> FastAPI:
    settings = Settings()
    overrides: dict = {}
    if store_path is not None:
        overrides["store_path"] = Path(store_path)
    if chroma_dir is not None:
        overrides["chroma_dir"] = Path(chroma_dir)
    if overrides:
        settings = settings.model_copy(update=overrides)

    store = SQLiteStore(settings.store_path)
    store.init_schema()
    index = ChromaIndex(settings.chroma_dir, model_name=settings.embedding_model)

    app = FastAPI(title="EHR Media Intelligence Platform")
    app.state.settings = settings
    app.state.store = store
    app.state.index = index

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/pipeline/run")
    def pipeline_run() -> dict:
        return run_full_pipeline(app.state.settings, app.state.store, app.state.index)

    @app.post("/search")
    def search_route(body: SearchBody) -> list[dict]:
        if not body.query or not body.query.strip():
            raise HTTPException(status_code=400, detail="query must not be empty")
        request = SearchRequest(
            query=body.query,
            resource_type=body.resource_type,
            date_from=body.date_from,
            date_to=body.date_to,
        )
        try:
            hits = search(request, app.state.index)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return [hit.model_dump() for hit in hits]

    @app.get("/patients/{patient_id}")
    def get_patient(patient_id: str) -> dict:
        bundle_row = app.state.store.get_bundle(patient_id)
        if bundle_row is None:
            raise HTTPException(status_code=404, detail="patient not found")

        bundle = json.loads(bundle_row["bundle_json"])
        resources = [
            {
                "resource_type": entry["resource"].get("resourceType"),
                "id": entry["resource"].get("id"),
            }
            for entry in bundle.get("entry", [])
            if entry.get("resource")
        ]
        summary = app.state.store.get_latest_summary(patient_id)

        return {
            "patient_id": patient_id,
            "valid": bundle_row["valid"],
            "validation_errors": bundle_row["validation_errors"],
            "resources": resources,
            "summary": summary,
        }

    frontend_dir = settings.project_root / "frontend"
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")

    return app


_default_app: FastAPI | None = None


def get_application() -> FastAPI:
    """Return the process-wide default app, building it on first call.

    This is what ``uvicorn backend.api.app:app`` resolves to via module
    ``__getattr__`` below; it uses real ``data/store``/``data/chroma`` paths
    from ``Settings()``, so it must only ever be constructed when something
    actually needs to serve traffic - never as a side effect of importing
    this module (e.g. during test collection).
    """
    global _default_app
    if _default_app is None:
        _default_app = create_app()
    return _default_app


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return get_application()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
