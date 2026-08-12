import shutil
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.app import create_app


def _client(tmp_path):
    app = create_app(store_path=tmp_path / "t.db", chroma_dir=tmp_path / "c")
    return TestClient(app)


def test_search_requires_query(tmp_path):
    client = _client(tmp_path)
    r = client.post("/search", json={"query": ""})
    assert r.status_code == 400


def test_search_requires_query_when_omitted(tmp_path):
    client = _client(tmp_path)
    r = client.post("/search", json={})
    assert r.status_code == 400


def test_search_requires_query_when_whitespace(tmp_path):
    client = _client(tmp_path)
    r = client.post("/search", json={"query": "   "})
    assert r.status_code == 400


def test_health(tmp_path):
    client = _client(tmp_path)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_pipeline_run_and_search_and_patient_detail(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    shutil.copy("data/raw/ehr_export.json", raw_dir / "ehr_export.json")
    shutil.copy("data/raw/scanned_notes.csv", raw_dir / "scanned_notes.csv")

    from backend.api.app import create_app as create_app_fn

    app = create_app_fn(store_path=tmp_path / "t.db", chroma_dir=tmp_path / "c")
    app.state.settings.raw_dir = raw_dir
    app.state.settings.processed_dir = tmp_path / "processed"
    client = TestClient(app)

    run_resp = client.post("/pipeline/run")
    assert run_resp.status_code == 200
    stats = run_resp.json()
    assert stats["patients_ingested"] > 0
    assert stats["bundles_valid"] > 0

    search_resp = client.post("/search", json={"query": "allergy"})
    assert search_resp.status_code == 200
    hits = search_resp.json()
    assert isinstance(hits, list)
    assert len(hits) <= 5

    patient_id = "p100"
    detail_resp = client.get(f"/patients/{patient_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["patient_id"] == patient_id
    assert "resources" in detail
    assert "summary" in detail


def test_patient_detail_not_found(tmp_path):
    client = _client(tmp_path)
    r = client.get("/patients/does-not-exist")
    assert r.status_code == 404


def test_frontend_mounted_at_root(tmp_path):
    client = _client(tmp_path)
    r = client.get("/")
    assert r.status_code == 200


def test_module_exposes_uvicorn_app():
    from backend.api import app as app_module

    assert isinstance(app_module.app, FastAPI)


def test_frontend_result_and_dialog_keyboard_contracts():
    index_html = Path("frontend/index.html").read_text(encoding="utf-8")
    app_js = Path("frontend/app.js").read_text(encoding="utf-8")

    assert 'id="results-list"\n          role="listbox"' in index_html
    assert 'role="option"' in app_js
    assert "setSelectedIndex(0, cards);" in app_js
    assert "active === els.drawer" in app_js
