from __future__ import annotations

import json
import os
import platform
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

from .db import connect

# Workloads are read-only and deterministic. Each benchmark records its own
# PostgreSQL EXPLAIN ANALYZE timing and buffer counters; no speed-up is assumed.
BENCHMARKS = {
    "delivery_window": """
        SELECT order_status, COUNT(*) AS orders,
               AVG(EXTRACT(EPOCH FROM (delivered_customer_at-purchase_timestamp))/86400.0)
                 FILTER (WHERE delivered_customer_at IS NOT NULL) AS avg_delivery_days
        FROM core.orders
        WHERE purchase_timestamp >= (SELECT MAX(purchase_timestamp)-INTERVAL '14 days' FROM core.orders)
        GROUP BY order_status
    """,
    "repeat_customer_distribution": """
        SELECT repeat_order_count, COUNT(*) AS customers
        FROM (
          SELECT customer_sk, COUNT(*)::INTEGER AS repeat_order_count
          FROM analytics.v_order_economics GROUP BY customer_sk
        ) x GROUP BY repeat_order_count
    """,
    "category_value": """
        SELECT COALESCE(pc.category_name_english, p.category_code, 'unknown') AS category,
               COUNT(*) AS item_count,
               COUNT(DISTINCT oi.order_id) AS order_count,
               SUM(oi.price_brl) AS merchandise_value_brl
        FROM core.order_items oi
        JOIN core.products p ON p.product_id = oi.product_id
        LEFT JOIN core.product_categories pc ON pc.category_code = p.category_code
        GROUP BY 1 ORDER BY merchandise_value_brl DESC LIMIT 20
    """,
}

INDEX_EXPERIMENT_QUERY = """
    SELECT o.order_status, COUNT(DISTINCT o.order_id) AS orders,
           COUNT(i.order_item_id) AS item_lines, SUM(i.price_brl) AS merchandise_value_brl
    FROM core.orders o
    LEFT JOIN core.order_items i ON i.order_id = o.order_id
    WHERE o.purchase_timestamp >= %s
    GROUP BY o.order_status
"""


def _explain(connection, query: str, params: tuple = ()) -> dict:
    row = connection.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, params).fetchone()
    payload = row[0]
    if isinstance(payload, str):
        payload = json.loads(payload)
    plan = payload[0]
    root = plan["Plan"]

    def collect_node_types(node: dict) -> set[str]:
        found = {node.get("Node Type", "unknown")}
        for child in node.get("Plans", []):
            found.update(collect_node_types(child))
        return found

    return {
        "planning_time_ms": float(plan.get("Planning Time", 0.0)),
        "execution_time_ms": float(plan.get("Execution Time", 0.0)),
        "shared_hit_blocks": int(root.get("Shared Hit Blocks", 0)),
        "shared_read_blocks": int(root.get("Shared Read Blocks", 0)),
        "root_node_type": root.get("Node Type"),
        "plan_node_types": sorted(collect_node_types(root)),
        "plan_rows_estimate": root.get("Plan Rows"),
        "actual_rows": root.get("Actual Rows"),
    }


def _measure(connection, query: str, repeats: int, warmups: int, params: tuple = ()) -> dict:
    for _ in range(warmups):
        _explain(connection, query, params)
    samples = [_explain(connection, query, params) for _ in range(repeats)]
    execution_times = [sample["execution_time_ms"] for sample in samples]
    planning_times = [sample["planning_time_ms"] for sample in samples]
    return {
        "repetitions": repeats,
        "warmups": warmups,
        "median_execution_time_ms": round(statistics.median(execution_times), 3),
        "min_execution_time_ms": round(min(execution_times), 3),
        "max_execution_time_ms": round(max(execution_times), 3),
        "median_planning_time_ms": round(statistics.median(planning_times), 3),
        "median_shared_hit_blocks": round(statistics.median(s["shared_hit_blocks"] for s in samples), 1),
        "median_shared_read_blocks": round(statistics.median(s["shared_read_blocks"] for s in samples), 1),
        "plan_node_types": sorted({node for sample in samples for node in sample["plan_node_types"]}),
    }


def _run_index_experiment(connection, repeats: int, warmups: int) -> dict:
    index_name = "ix_orders_purchase_timestamp"
    cutoff = connection.execute(
        "SELECT MAX(purchase_timestamp) - INTERVAL '7 days' FROM core.orders"
    ).fetchone()[0]
    if cutoff is None:
        raise RuntimeError("Cannot benchmark the timestamp index: core.orders is empty.")

    no_index_result = None
    with_index_result = None
    try:
        connection.execute(f"DROP INDEX IF EXISTS core.{index_name}")
        connection.execute("ANALYZE core.orders")
        connection.commit()

        no_index_result = _measure(connection, INDEX_EXPERIMENT_QUERY, repeats, warmups, (cutoff,))
        connection.commit()

        connection.execute(f"CREATE INDEX {index_name} ON core.orders(purchase_timestamp)")
        connection.execute("ANALYZE core.orders")
        connection.commit()

        with_index_result = _measure(connection, INDEX_EXPERIMENT_QUERY, repeats, warmups, (cutoff,))
        connection.commit()
    finally:
        # Restore the schema's expected index even if a measurement fails.
        connection.rollback()
        connection.execute(
            f"CREATE INDEX IF NOT EXISTS {index_name} ON core.orders(purchase_timestamp)"
        )
        connection.execute("ANALYZE core.orders")
        connection.commit()

    no_index_ms = no_index_result["median_execution_time_ms"]
    with_index_ms = with_index_result["median_execution_time_ms"]
    change_pct = None if no_index_ms == 0 else round(100.0 * (with_index_ms - no_index_ms) / no_index_ms, 2)
    return {
        "index": f"core.{index_name}",
        "query": "Seven-day order-window aggregation joined to order-item lines.",
        "index_absent": no_index_result,
        "index_present": with_index_result,
        "execution_time_change_pct_with_index_vs_without": change_pct,
        "interpretation": "Negative means the indexed run was faster; positive means it was slower on this run. This is a measured result, not a promised improvement.",
    }


def run_benchmarks(output_path: str | Path, repeats: int = 7, warmups: int = 1) -> dict:
    if repeats < 3:
        raise ValueError("Use at least 3 measured repetitions; 7 is recommended.")
    results = {}
    with connect() as connection:
        pg_version = connection.execute("SELECT version()").fetchone()[0]
        database_size = connection.execute("SELECT pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
        connection.execute("ANALYZE")
        for name, query in BENCHMARKS.items():
            results[name] = _measure(connection, query, repeats, warmups)
        index_experiment = _run_index_experiment(connection, repeats, warmups)
    report = {
        "project": "MarketPulse",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "postgresql_version": pg_version,
        "database_size": database_size,
        "client_environment": {
            "platform": platform.platform(),
            "python_version": sys.version.split()[0],
            "processor": platform.processor() or "not reported by operating system",
            "logical_cpu_count": os.cpu_count(),
        },
        "execution_location_note": "EXPLAIN ANALYZE execution and buffer counters are measured by the PostgreSQL server. Client CPU/OS fields describe the machine running this Python command; managed database host hardware may not be exposed.",
        "method": "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON), one warm-up, repeated measured runs, median/min/max reported.",
        "reproducibility_notes": [
            "Results depend on PostgreSQL version, hardware, data volume, cache state and concurrent workload.",
            "Do not compare timings across different machines as a controlled speed-up experiment.",
            "The benchmark reports observed timings; it does not claim an improvement unless a before/after experiment is separately documented.",
        ],
        "benchmarks": results,
        "index_experiment": index_experiment,
    }
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
