def test_init_schema_and_quarantine(store):
    qid = store.add_quarantine(
        reason="missing patient_id", source_format="csv", raw_payload='{"x":1}'
    )
    assert qid >= 1
