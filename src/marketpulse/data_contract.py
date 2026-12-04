"""Dataset contract checks for the original Olist CSV export.

No business metrics are inferred here. This module validates file presence,
headers, required identifiers, duplicate natural keys, and row counts.
"""
from __future__ import annotations

import csv
import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


class DatasetValidationError(ValueError):
    """Raised when source files do not meet the documented Olist contract."""


@dataclass(frozen=True)
class FileSpec:
    filename: str
    columns: tuple[str, ...]
    key_columns: tuple[str, ...] = ()
    required_nonempty: tuple[str, ...] = ()


FILE_SPECS: tuple[FileSpec, ...] = (
    FileSpec("olist_customers_dataset.csv", (
        "customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"
    ), ("customer_id",), ("customer_id", "customer_unique_id")),
    FileSpec("olist_geolocation_dataset.csv", (
        "geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state"
    )),
    FileSpec("olist_order_items_dataset.csv", (
        "order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date", "price", "freight_value"
    ), ("order_id", "order_item_id"), ("order_id", "order_item_id", "product_id", "seller_id", "price", "freight_value")),
    FileSpec("olist_order_payments_dataset.csv", (
        "order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"
    ), ("order_id", "payment_sequential"), ("order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value")),
    FileSpec("olist_order_reviews_dataset.csv", (
        "review_id", "order_id", "review_score", "review_comment_title", "review_comment_message",
        "review_creation_date", "review_answer_timestamp"
    ), (), ("order_id",)),
    FileSpec("olist_orders_dataset.csv", (
        "order_id", "customer_id", "order_status", "order_purchase_timestamp", "order_approved_at",
        "order_delivered_carrier_date", "order_delivered_customer_date", "order_estimated_delivery_date"
    ), ("order_id",), ("order_id", "customer_id", "order_status", "order_purchase_timestamp")),
    FileSpec("olist_products_dataset.csv", (
        "product_id", "product_category_name", "product_name_lenght", "product_description_lenght",
        "product_photos_qty", "product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"
    ), ("product_id",), ("product_id",)),
    FileSpec("olist_sellers_dataset.csv", (
        "seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"
    ), ("seller_id",), ("seller_id",)),
    FileSpec("product_category_name_translation.csv", (
        "product_category_name", "product_category_name_english"
    ), ("product_category_name",), ("product_category_name",)),
)


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _key(row: dict[str, str], columns: Iterable[str]) -> tuple[str, ...]:
    return tuple((row.get(column) or "").strip() for column in columns)


def profile_file(path: Path, spec: FileSpec) -> dict:
    if not path.is_file():
        raise DatasetValidationError(f"Missing required file: {path}")

    row_count = 0
    duplicate_key_rows = 0
    malformed_row_count = 0
    missing_required: dict[str, int] = {column: 0 for column in spec.required_nonempty}
    seen: set[tuple[str, ...]] = set()

    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        actual = tuple(reader.fieldnames or ())
        if actual != spec.columns:
            raise DatasetValidationError(
                f"{spec.filename}: column names/order differ from the source contract; "
                f"expected {list(spec.columns)}, found {list(actual)}"
            )
        for row in reader:
            row_count += 1
            if None in row or any(value is None for value in row.values()):
                malformed_row_count += 1
            for column in spec.required_nonempty:
                if not (row.get(column) or "").strip():
                    missing_required[column] += 1
            if spec.key_columns:
                natural_key = _key(row, spec.key_columns)
                if any(not part for part in natural_key):
                    duplicate_key_rows += 1  # malformed empty natural key
                elif natural_key in seen:
                    duplicate_key_rows += 1
                else:
                    seen.add(natural_key)

    return {
        "file": spec.filename,
        "rows": row_count,
        "columns": len(actual),
        "sha256": sha256_file(path),
        "duplicate_or_empty_key_rows": duplicate_key_rows,
        "malformed_row_count": malformed_row_count,
        "missing_required_values": missing_required,
    }


def validate_dataset(data_dir: str | Path) -> dict:
    root = Path(data_dir)
    profiles = [profile_file(root / spec.filename, spec) for spec in FILE_SPECS]
    issues = []
    for profile in profiles:
        if profile["rows"] == 0:
            issues.append(f"{profile['file']} contains no data rows")
        if profile["duplicate_or_empty_key_rows"]:
            issues.append(
                f"{profile['file']} has {profile['duplicate_or_empty_key_rows']} duplicate/empty natural-key rows"
            )
        if profile["malformed_row_count"]:
            issues.append(f"{profile['file']} has {profile['malformed_row_count']} rows with missing/extra CSV fields")
        for column, count in profile["missing_required_values"].items():
            if count:
                issues.append(f"{profile['file']} has {count} empty values in required column {column}")
    return {
        "dataset": "Olist Brazilian E-Commerce Public Dataset",
        "data_directory": str(root.resolve()),
        "files": profiles,
        "total_source_rows": sum(item["rows"] for item in profiles),
        "valid": not issues,
        "issues": issues,
    }


def assert_valid_dataset(data_dir: str | Path) -> dict:
    report = validate_dataset(data_dir)
    if not report["valid"]:
        raise DatasetValidationError("Dataset validation failed:\n- " + "\n- ".join(report["issues"]))
    return report
