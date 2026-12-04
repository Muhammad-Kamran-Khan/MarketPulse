# Build and verification status

Build package: **MarketPulse 1.0.0**

## Verified in the artifact-building environment

- Python modules compile successfully with `compileall`.
- CLI argument parser starts and displays all six commands (`validate`, `init-db`, `load`, `report`, `quality`, `benchmark`).
- Unit/static test suite: **11 passed**.
- Optional PostgreSQL end-to-end integration test: **1 skipped**, because `TEST_DATABASE_URL` was not configured.
- All included test fixtures are synthetic and are used only for code/ETL integration testing; they are never used to calculate the Olist KPI report.

## Not verified in this environment

- The original Olist CSV archive was not downloaded into the build environment. The ZIP therefore does not contain raw marketplace data or pre-generated real-data KPI statistics.
- No PostgreSQL server, Docker executable, or psycopg driver was available in the build environment. The PostgreSQL DDL, `COPY` loader, materialized-view refresh, trigger, KPI queries, and `EXPLAIN ANALYZE` benchmark were not executed end-to-end here.
- An editable package install could not complete because this environment had no network access to retrieve build dependencies. Tests were run directly with `PYTHONPATH=src`.

This is a complete, runnable project implementation with local unit tests and an optional database integration suite, but it must not be represented as having passed a full real-data PostgreSQL integration run until the steps in the main README have been executed against a PostgreSQL instance with the original Olist data.

## Required final verification on the user's machine

1. Download the nine original Olist CSV files and run `marketpulse validate`.
2. Run `marketpulse init-db` and `marketpulse load` against an analysis database.
3. Set `TEST_DATABASE_URL` to a separate disposable database and run `pytest -q` to execute the PostgreSQL end-to-end test; it loads synthetic rows into that test database.
4. Generate KPI, data-quality, and benchmark JSON reports from the analysis database containing the original Olist data.
5. Inspect anomalies and retain the reports, file hashes, PostgreSQL version, and machine configuration before writing application statistics.
