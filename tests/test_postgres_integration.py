"""End-to-end PostgreSQL verification on a disposable test database.

Set TEST_DATABASE_URL to a database that may be rebuilt. This test creates the
schema and loads a tiny synthetic fixture to exercise COPY, constraints,
views, trigger auditing, the materialized view, KPI reporting and benchmarks.
It deliberately does not use the real Olist CSVs for this integration test.
"""
import csv
import os
from pathlib import Path

import pytest

from marketpulse.data_contract import FILE_SPECS


SYNTHETIC_ROWS = {
    "olist_customers_dataset.csv": [
        {"customer_id": "customer-1", "customer_unique_id": "person-1", "customer_zip_code_prefix": "12345", "customer_city": "sample_city", "customer_state": "SP"}
    ],
    "olist_geolocation_dataset.csv": [
        {"geolocation_zip_code_prefix": "12345", "geolocation_lat": "-23.5500000", "geolocation_lng": "-46.6300000", "geolocation_city": "sample_city", "geolocation_state": "SP"},
        {"geolocation_zip_code_prefix": "12345", "geolocation_lat": "-23.5520000", "geolocation_lng": "-46.6320000", "geolocation_city": "sample_city", "geolocation_state": "SP"},
    ],
    "olist_order_items_dataset.csv": [
        {"order_id": "order-1", "order_item_id": "1", "product_id": "product-1", "seller_id": "seller-1", "shipping_limit_date": "2017-01-02 00:00:00", "price": "100.00", "freight_value": "10.00"}
    ],
    "olist_order_payments_dataset.csv": [
        {"order_id": "order-1", "payment_sequential": "1", "payment_type": "credit_card", "payment_installments": "1", "payment_value": "110.00"}
    ],
    "olist_order_reviews_dataset.csv": [
        {"review_id": "review-1", "order_id": "order-1", "review_score": "5", "review_comment_title": "Great", "review_comment_message": "Arrived early", "review_creation_date": "2017-01-05 00:00:00", "review_answer_timestamp": "2017-01-06 00:00:00"}
    ],
    "olist_orders_dataset.csv": [
        {"order_id": "order-1", "customer_id": "customer-1", "order_status": "delivered", "order_purchase_timestamp": "2017-01-01 12:00:00", "order_approved_at": "2017-01-01 12:30:00", "order_delivered_carrier_date": "2017-01-03 00:00:00", "order_delivered_customer_date": "2017-01-04 00:00:00", "order_estimated_delivery_date": "2017-01-05 00:00:00"}
    ],
    "olist_products_dataset.csv": [
        {"product_id": "product-1", "product_category_name": "electronics", "product_name_lenght": "20", "product_description_lenght": "100", "product_photos_qty": "1", "product_weight_g": "500", "product_length_cm": "10", "product_height_cm": "10", "product_width_cm": "10"}
    ],
    "olist_sellers_dataset.csv": [
        {"seller_id": "seller-1", "seller_zip_code_prefix": "54321", "seller_city": "seller_city", "seller_state": "SP"}
    ],
    "product_category_name_translation.csv": [
        {"product_category_name": "electronics", "product_category_name_english": "electronics"}
    ],
}


def _write_synthetic_dataset(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for spec in FILE_SPECS:
        with (directory / spec.filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=spec.columns)
            writer.writeheader()
            writer.writerows(SYNTHETIC_ROWS[spec.filename])


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not configured")
def test_postgres_end_to_end_pipeline_on_disposable_database(tmp_path, monkeypatch):
    pytest.importorskip("psycopg")
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])

    from marketpulse.benchmarking import run_benchmarks
    from marketpulse.db import connect
    from marketpulse.ingest import initialize_database, load_dataset
    from marketpulse.reporting import build_report

    _write_synthetic_dataset(tmp_path / "synthetic")
    initialize_database()
    load_result = load_dataset(tmp_path / "synthetic")
    assert load_result["status"] == "succeeded"
    assert load_result["total_source_rows"] == 10

    report = build_report()
    assert report["summary_kpis"]["total_orders"] == 1
    assert report["summary_kpis"]["delivered_orders"] == 1
    assert report["summary_kpis"]["on_time_rate_pct"] == 100.0
    assert report["customer_retention"]["unique_customers"] == 1
    assert report["delivery_review_comparison"][0]["average_review_score"] == 5.0

    with connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM core.zip_geolocation").fetchone()[0] == 1
        assert connection.execute("SELECT source_point_count FROM core.zip_geolocation").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM analytics.mv_monthly_commerce_summary").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM audit.dataset_load_events WHERE new_status='succeeded'").fetchone()[0] >= 1
        assert connection.execute("SELECT COUNT(*) FROM analytics.v_order_economics").fetchone()[0] == 1

    benchmark = run_benchmarks(tmp_path / "benchmark.json", repeats=3, warmups=1)
    assert set(benchmark["benchmarks"]) == {"delivery_window", "repeat_customer_distribution", "category_value"}
    assert benchmark["index_experiment"]["index_present"]["median_execution_time_ms"] >= 0
