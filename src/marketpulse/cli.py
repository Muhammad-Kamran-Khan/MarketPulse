from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .benchmarking import run_benchmarks
from .data_contract import DatasetValidationError, validate_dataset
from .ingest import initialize_database, load_dataset
from .reporting import write_report
from .db import connect

ROOT = Path(__file__).resolve().parents[2]


def _print_json(payload) -> None:
    print(json.dumps(payload, indent=2, default=str))


def _database_quality() -> list[dict]:
    sql = (ROOT / "sql" / "04_quality_checks.sql").read_text(encoding="utf-8")
    with connect() as connection:
        cur = connection.execute(sql)
        return [dict(zip([c.name for c in cur.description], row)) for row in cur.fetchall()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketpulse",
        description="Reproducible PostgreSQL analytics for the Olist e-commerce dataset.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="Validate the nine original CSV files without a database.")
    validate.add_argument("--data-dir", default="data/raw")
    validate.add_argument("--out", default=None)

    sub.add_parser("init-db", help="Create schemas, staging tables, constraints, indexes and views.")

    load = sub.add_parser("load", help="COPY source CSVs to staging and atomically rebuild normalized core tables.")
    load.add_argument("--data-dir", default="data/raw")

    report = sub.add_parser("report", help="Calculate real-data KPIs and export a JSON report.")
    report.add_argument("--out", default="reports/marketpulse_kpis.json")

    quality = sub.add_parser("quality", help="Run database-level data-quality diagnostics.")
    quality.add_argument("--out", default="reports/data_quality.json")

    benchmark = sub.add_parser("benchmark", help="Run PostgreSQL EXPLAIN ANALYZE benchmark workloads.")
    benchmark.add_argument("--out", default="reports/query_benchmark.json")
    benchmark.add_argument("--repeats", type=int, default=7)
    benchmark.add_argument("--warmups", type=int, default=1)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "validate":
            result = validate_dataset(args.data_dir)
            _print_json(result)
            if args.out:
                path = Path(args.out)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            return 0 if result["valid"] else 2
        if args.command == "init-db":
            initialize_database()
            print("Database schemas, tables, constraints, indexes and views initialized.")
            return 0
        if args.command == "load":
            result = load_dataset(args.data_dir)
            _print_json(result)
            return 0
        if args.command == "report":
            result = write_report(args.out)
            print(f"KPI report written to {Path(args.out).resolve()}")
            _print_json(result["summary_kpis"])
            _print_json(result["customer_retention"])
            return 0
        if args.command == "quality":
            result = _database_quality()
            path = Path(args.out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
            _print_json(result)
            return 0
        if args.command == "benchmark":
            result = run_benchmarks(args.out, repeats=args.repeats, warmups=args.warmups)
            print(f"Benchmark report written to {Path(args.out).resolve()}")
            _print_json(result)
            return 0
    except (DatasetValidationError, RuntimeError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # keep CLI failure visible; details are useful when debugging ETL/DB setup
        print(f"UNEXPECTED ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
