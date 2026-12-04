from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path

from .db import connect


def _json_value(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _rows(connection, sql: str) -> list[dict]:
    cursor = connection.execute(sql)
    names = [column.name for column in cursor.description]
    return [{name: _json_value(value) for name, value in zip(names, row)} for row in cursor.fetchall()]


def build_report() -> dict:
    """Calculate KPIs from the loaded Olist core tables; no hard-coded results."""
    with connect() as connection:
        counts = _rows(connection, """
            SELECT 'orders' AS entity, COUNT(*)::BIGINT AS row_count FROM core.orders
            UNION ALL SELECT 'customers', COUNT(*) FROM core.customers
            UNION ALL SELECT 'customer_accounts', COUNT(*) FROM core.customer_accounts
            UNION ALL SELECT 'sellers', COUNT(*) FROM core.sellers
            UNION ALL SELECT 'products', COUNT(*) FROM core.products
            UNION ALL SELECT 'order_items', COUNT(*) FROM core.order_items
            UNION ALL SELECT 'payments', COUNT(*) FROM core.order_payments
            UNION ALL SELECT 'review_rows', COUNT(*) FROM core.order_reviews
            UNION ALL SELECT 'zip_geolocation_prefixes', COUNT(*) FROM core.zip_geolocation
        """)
        summary = _rows(connection, """
            SELECT COUNT(*)::BIGINT AS total_orders,
                   COUNT(*) FILTER (WHERE order_status='delivered')::BIGINT AS delivered_orders,
                   COUNT(*) FILTER (WHERE order_status='canceled')::BIGINT AS canceled_orders,
                   ROUND(100.0 * COUNT(*) FILTER (WHERE order_status='canceled')
                     / NULLIF(COUNT(*),0), 2) AS cancellation_rate_pct,
                   COUNT(*) FILTER (WHERE item_lines > 0)::BIGINT AS orders_with_items,
                   ROUND(SUM(merchandise_value_brl) / NULLIF(COUNT(*) FILTER (WHERE item_lines > 0),0), 2)
                     AS average_merchandise_value_per_order_brl,
                   ROUND(100.0 * SUM(freight_value_brl)
                     / NULLIF(SUM(merchandise_value_brl),0), 2) AS freight_to_merchandise_ratio_pct,
                   COUNT(*) FILTER (WHERE order_status='delivered' AND delivered_on_time IS NOT NULL)::BIGINT AS delivery_eligible_orders,
                   COUNT(*) FILTER (WHERE order_status='delivered' AND delivered_on_time IS TRUE)::BIGINT AS on_time_orders,
                   COUNT(*) FILTER (WHERE order_status='delivered' AND delivered_on_time IS FALSE)::BIGINT AS late_orders,
                   ROUND(100.0 * COUNT(*) FILTER (WHERE order_status='delivered' AND delivered_on_time IS TRUE)
                     / NULLIF(COUNT(*) FILTER (WHERE order_status='delivered' AND delivered_on_time IS NOT NULL),0), 2) AS on_time_rate_pct,
                   ROUND((AVG(GREATEST(delivery_delta_hours,0)) FILTER (WHERE order_status='delivered' AND delivered_on_time IS FALSE))::NUMERIC, 2)
                     AS average_lateness_hours,
                   ROUND(AVG(average_review_score)::NUMERIC, 2) AS average_order_review_score,
                   SUM(merchandise_value_brl)::NUMERIC(18,2) AS merchandise_value_brl,
                   SUM(freight_value_brl)::NUMERIC(18,2) AS freight_value_brl,
                   SUM(paid_value_brl)::NUMERIC(18,2) AS payment_value_brl
            FROM analytics.v_order_economics
        """)
        retention = _rows(connection, """
            SELECT COUNT(*)::BIGINT AS unique_customers,
                   COUNT(*) FILTER (WHERE is_repeat_customer)::BIGINT AS repeat_customers,
                   ROUND(100.0 * COUNT(*) FILTER (WHERE is_repeat_customer)
                     / NULLIF(COUNT(*),0), 2) AS repeat_customer_rate_pct,
                   ROUND(AVG(order_count)::NUMERIC, 3) AS average_orders_per_customer
            FROM analytics.v_customer_retention
        """)
        delivery_review = _rows(connection, """
            SELECT delivery_group, delivered_orders, reviewed_orders, average_review_score,
                   median_delivery_delta_hours
            FROM analytics.v_delivery_review_comparison ORDER BY delivery_group
        """)
        monthly = _rows(connection, """
            SELECT * FROM analytics.v_monthly_commerce_trends ORDER BY purchase_month
        """)
        rfm_segments = _rows(connection, """
            SELECT recency_score, frequency_score, monetary_score,
                   COUNT(*)::BIGINT AS customers
            FROM analytics.v_customer_rfm
            GROUP BY recency_score, frequency_score, monetary_score
            ORDER BY recency_score, frequency_score, monetary_score
        """)
        top_categories = _rows(connection, """
            SELECT * FROM analytics.v_category_ranked
            ORDER BY merchandise_value_rank, category LIMIT 15
        """)
        top_sellers = _rows(connection, """
            SELECT seller_id, city, state, orders, items_sold, merchandise_value_brl,
                   freight_value_brl, average_purchase_to_delivery_days
            FROM analytics.v_seller_performance
            ORDER BY merchandise_value_brl DESC LIMIT 15
        """)
        payments = _rows(connection, """
            SELECT * FROM analytics.v_payment_mix
            ORDER BY payment_value_brl DESC
        """)
        quality = _rows(connection, (Path(__file__).resolve().parents[2] / "sql" / "04_quality_checks.sql").read_text(encoding="utf-8"))
        version = _rows(connection, "SELECT version() AS postgresql_version")
        latest_load = _rows(connection, """
            SELECT load_id, started_at, finished_at, status, snapshot_sha256,
                   row_counts, source_manifest
            FROM audit.dataset_loads ORDER BY load_id DESC LIMIT 1
        """)

    return {
        "project": "MarketPulse",
        "dataset": "Olist Brazilian E-Commerce Public Dataset",
        "currency": "BRL",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "postgresql_version": version[0]["postgresql_version"],
        "latest_dataset_load": latest_load[0] if latest_load else None,
        "table_counts": counts,
        "summary_kpis": summary[0],
        "customer_retention": retention[0],
        "delivery_review_comparison": delivery_review,
        "monthly_commerce_trends": monthly,
        "customer_rfm_segments": rfm_segments,
        "top_categories": top_categories,
        "top_sellers": top_sellers,
        "payment_mix": payments,
        "data_quality_checks": quality,
        "metric_caveats": [
            "On-time rate uses delivered orders with both actual and estimated delivery timestamps.",
            "The delivery/review comparison is descriptive and does not establish causation.",
            "Merchandise value is sum of order-item prices; it is not net revenue or profit.",
            "Payment value is reported separately to avoid double-counting payments against item lines.",
            "Repeat customer identity uses customer_unique_id via the customer dimension, not customer_id.",
            "The source timestamp values are preserved as naive timestamps; no timezone conversion is inferred.",
        ],
    }


def write_report(output_path: str | Path) -> dict:
    report = build_report()
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return report
