import csv
from pathlib import Path

import pytest

from marketpulse.data_contract import DatasetValidationError, FILE_SPECS, validate_dataset


def _write_minimal_dataset(root: Path) -> None:
    for spec in FILE_SPECS:
        row = {column: "x" for column in spec.columns}
        # Provide values for numeric/date fields that are not validated here but should be plausible.
        overrides = {
            "order_item_id": "1", "payment_sequential": "1", "payment_installments": "1",
            "review_score": "5", "order_status": "delivered",
            "order_purchase_timestamp": "2017-01-01 10:00:00",
            "price": "10.00", "freight_value": "2.00", "payment_value": "12.00",
            "geolocation_lat": "-23.5", "geolocation_lng": "-46.6",
            "product_weight_g": "500", "product_length_cm": "10", "product_height_cm": "10", "product_width_cm": "10",
        }
        row.update({key: value for key, value in overrides.items() if key in spec.columns})
        with (root / spec.filename).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=spec.columns)
            writer.writeheader()
            writer.writerow(row)


def test_valid_contract_profiles_all_nine_files(tmp_path):
    _write_minimal_dataset(tmp_path)
    result = validate_dataset(tmp_path)
    assert result["valid"] is True
    assert len(result["files"]) == 9
    assert result["total_source_rows"] == 9
    assert all(item["sha256"] for item in result["files"])


def test_missing_file_fails(tmp_path):
    with pytest.raises(DatasetValidationError, match="Missing required file"):
        validate_dataset(tmp_path)


def test_missing_header_fails(tmp_path):
    _write_minimal_dataset(tmp_path)
    (tmp_path / "olist_orders_dataset.csv").write_text("order_id,customer_id\n1,2\n", encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="column names/order differ"):
        validate_dataset(tmp_path)


def test_duplicate_composite_order_item_key_is_reported(tmp_path):
    _write_minimal_dataset(tmp_path)
    path = tmp_path / "olist_order_items_dataset.csv"
    with path.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["x", "1", "x", "x", "x", "10.00", "2.00"])
    result = validate_dataset(tmp_path)
    item_file = next(item for item in result["files"] if item["file"] == path.name)
    assert item_file["duplicate_or_empty_key_rows"] == 1
    assert result["valid"] is False


def test_review_id_is_not_treated_as_unique(tmp_path):
    _write_minimal_dataset(tmp_path)
    path = tmp_path / "olist_order_reviews_dataset.csv"
    with path.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["x", "another-order", "4", "", "", "", ""])
    result = validate_dataset(tmp_path)
    review_file = next(item for item in result["files"] if item["file"] == path.name)
    assert review_file["duplicate_or_empty_key_rows"] == 0


def test_column_order_is_checked_before_positional_copy(tmp_path):
    _write_minimal_dataset(tmp_path)
    path = tmp_path / "olist_orders_dataset.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    headers = lines[0].split(",")
    headers[0], headers[1] = headers[1], headers[0]
    path.write_text(",".join(headers) + "\n" + lines[1] + "\n", encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="column names/order differ"):
        validate_dataset(tmp_path)


def test_malformed_row_width_is_reported(tmp_path):
    _write_minimal_dataset(tmp_path)
    path = tmp_path / "olist_orders_dataset.csv"
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write("order-2,customer-2,delivered,2017-01-02 10:00:00\n")
    result = validate_dataset(tmp_path)
    order_file = next(item for item in result["files"] if item["file"] == path.name)
    assert order_file["malformed_row_count"] == 1
    assert result["valid"] is False
