from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .data_contract import FILE_SPECS, assert_valid_dataset
from .db import connect, execute_sql_file

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "sql"

STAGING_TABLES = {
    "olist_customers_dataset.csv": ("staging.olist_customers_raw", [
        "customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"]),
    "olist_geolocation_dataset.csv": ("staging.olist_geolocation_raw", [
        "geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state"]),
    "olist_order_items_dataset.csv": ("staging.olist_order_items_raw", [
        "order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date", "price", "freight_value"]),
    "olist_order_payments_dataset.csv": ("staging.olist_order_payments_raw", [
        "order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"]),
    "olist_order_reviews_dataset.csv": ("staging.olist_order_reviews_raw", [
        "review_id", "order_id", "review_score", "review_comment_title", "review_comment_message",
        "review_creation_date", "review_answer_timestamp"]),
    "olist_orders_dataset.csv": ("staging.olist_orders_raw", [
        "order_id", "customer_id", "order_status", "order_purchase_timestamp", "order_approved_at",
        "order_delivered_carrier_date", "order_delivered_customer_date", "order_estimated_delivery_date"]),
    "olist_products_dataset.csv": ("staging.olist_products_raw", [
        "product_id", "product_category_name", "product_name_lenght", "product_description_lenght",
        "product_photos_qty", "product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"]),
    "olist_sellers_dataset.csv": ("staging.olist_sellers_raw", [
        "seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"]),
    "product_category_name_translation.csv": ("staging.product_category_translation_raw", [
        "product_category_name", "product_category_name_english"]),
}


def initialize_database() -> None:
    with connect() as connection:
        execute_sql_file(connection, SQL_DIR / "01_schema.sql")
        execute_sql_file(connection, SQL_DIR / "03_analytics.sql")


def load_dataset(data_dir: str | Path) -> dict:
    """Validate, COPY all nine source files to staging, then atomically rebuild core."""
    root = Path(data_dir)
    validation = assert_valid_dataset(root)
    row_counts = {profile["file"]: profile["rows"] for profile in validation["files"]}
    manifest = validation["files"]
    fingerprint_input = "\n".join(f"{item['file']}:{item['sha256']}" for item in sorted(manifest, key=lambda x: x["file"]))
    snapshot_sha256 = hashlib.sha256(fingerprint_input.encode("utf-8")).hexdigest()
    conn = connect()
    load_id = None
    try:
        with conn.transaction():
            row = conn.execute(
                "INSERT INTO audit.dataset_loads (source_name, status, row_counts, source_manifest, snapshot_sha256) "
                "VALUES (%s, 'running', %s::jsonb, %s::jsonb, %s) RETURNING load_id",
                ("Olist Kaggle dataset", json.dumps(row_counts), json.dumps(manifest), snapshot_sha256),
            ).fetchone()
            load_id = row[0]

        with conn.transaction():
            for spec in FILE_SPECS:
                table, columns = STAGING_TABLES[spec.filename]
                quoted_cols = ", ".join(f'"{name}"' for name in columns)
                conn.execute(f"TRUNCATE TABLE {table}")
                copy_sql = f"COPY {table} ({quoted_cols}) FROM STDIN WITH (FORMAT CSV, HEADER TRUE, NULL '')"
                with conn.cursor().copy(copy_sql) as copy, (root / spec.filename).open("rb") as source:
                    while chunk := source.read(1024 * 1024):
                        copy.write(chunk)
            execute_sql_file(conn, SQL_DIR / "02_transform.sql")
            execute_sql_file(conn, SQL_DIR / "03_analytics.sql")
            conn.execute("REFRESH MATERIALIZED VIEW analytics.mv_monthly_commerce_summary")
            # Commit the data model and successful audit transition together.
            conn.execute(
                "UPDATE audit.dataset_loads SET finished_at=clock_timestamp(), status='succeeded', notes=%s WHERE load_id=%s",
                ("Transactional full refresh; source timestamps preserved as naive TIMESTAMP.", load_id),
            )

        return {"status": "succeeded", "load_id": load_id, "snapshot_sha256": snapshot_sha256,
                "row_counts": row_counts, "total_source_rows": validation["total_source_rows"]}
    except Exception as exc:
        if load_id is not None:
            try:
                with conn.transaction():
                    conn.execute(
                        "UPDATE audit.dataset_loads SET finished_at=clock_timestamp(), status='failed', notes=%s WHERE load_id=%s",
                        (f"{type(exc).__name__}: {exc}"[:4000], load_id),
                    )
            except Exception:
                conn.rollback()
        raise
    finally:
        conn.close()
