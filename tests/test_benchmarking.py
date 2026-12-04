from marketpulse.benchmarking import BENCHMARKS


def test_benchmarks_are_read_only_select_queries():
    assert len(BENCHMARKS) >= 3
    for name, query in BENCHMARKS.items():
        normalized = query.strip().lower()
        assert normalized.startswith("select")
        assert not any(token in normalized for token in ("insert ", "update ", "delete ", "drop ", "truncate "))
        assert name


def test_database_schema_contains_expected_engineering_features():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    schema = (root / "sql" / "01_schema.sql").read_text(encoding="utf-8").lower()
    analytics = (root / "sql" / "03_analytics.sql").read_text(encoding="utf-8").lower()
    assert "primary key" in schema
    assert "references core." in schema
    assert "check (" in schema
    assert "create trigger" in schema
    assert "language plpgsql" in schema
    assert "create materialized view" in analytics
    assert "lag(" in analytics and "ntile(5)" in analytics and "dense_rank()" in analytics


def test_index_experiment_uses_same_fixed_cutoff_and_is_read_only():
    from marketpulse.benchmarking import INDEX_EXPERIMENT_QUERY

    normalized = INDEX_EXPERIMENT_QUERY.strip().lower()
    assert normalized.startswith("select")
    assert "%s" in INDEX_EXPERIMENT_QUERY
    assert "drop index" not in normalized
    assert "create index" not in normalized


def test_etl_copy_columns_match_source_contract_order():
    from marketpulse.data_contract import FILE_SPECS
    from marketpulse.ingest import STAGING_TABLES

    assert set(STAGING_TABLES) == {spec.filename for spec in FILE_SPECS}
    for spec in FILE_SPECS:
        _, columns = STAGING_TABLES[spec.filename]
        assert tuple(columns) == spec.columns
