SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS quarantine (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reason TEXT NOT NULL,
    source_format TEXT NOT NULL,
    raw_payload TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS fhir_bundles (
    patient_id TEXT PRIMARY KEY,
    bundle_json TEXT NOT NULL,
    valid INTEGER NOT NULL,
    validation_errors TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS summaries (
    patient_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    summary_text TEXT NOT NULL,
    confidence TEXT NOT NULL,
    disclaimer TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (patient_id, content_hash)
);

CREATE TABLE IF NOT EXISTS indexed_records (
    record_id TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL
);
"""
