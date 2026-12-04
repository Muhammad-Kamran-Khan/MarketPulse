-- MarketPulse PostgreSQL schema
-- Code licence: MIT. Source dataset is separately licensed by its provider.
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS analytics;
CREATE SCHEMA IF NOT EXISTS audit;

-- Staging tables mirror the source CSV headers. Text columns defer parsing until
-- the transformation transaction so malformed values fail atomically.
CREATE TABLE IF NOT EXISTS staging.olist_customers_raw (
  customer_id TEXT, customer_unique_id TEXT, customer_zip_code_prefix TEXT,
  customer_city TEXT, customer_state TEXT
);
CREATE TABLE IF NOT EXISTS staging.olist_geolocation_raw (
  geolocation_zip_code_prefix TEXT, geolocation_lat TEXT, geolocation_lng TEXT,
  geolocation_city TEXT, geolocation_state TEXT
);
CREATE TABLE IF NOT EXISTS staging.olist_order_items_raw (
  order_id TEXT, order_item_id TEXT, product_id TEXT, seller_id TEXT,
  shipping_limit_date TEXT, price TEXT, freight_value TEXT
);
CREATE TABLE IF NOT EXISTS staging.olist_order_payments_raw (
  order_id TEXT, payment_sequential TEXT, payment_type TEXT,
  payment_installments TEXT, payment_value TEXT
);
CREATE TABLE IF NOT EXISTS staging.olist_order_reviews_raw (
  review_id TEXT, order_id TEXT, review_score TEXT, review_comment_title TEXT,
  review_comment_message TEXT, review_creation_date TEXT,
  review_answer_timestamp TEXT
);
CREATE TABLE IF NOT EXISTS staging.olist_orders_raw (
  order_id TEXT, customer_id TEXT, order_status TEXT,
  order_purchase_timestamp TEXT, order_approved_at TEXT,
  order_delivered_carrier_date TEXT, order_delivered_customer_date TEXT,
  order_estimated_delivery_date TEXT
);
CREATE TABLE IF NOT EXISTS staging.olist_products_raw (
  product_id TEXT, product_category_name TEXT,
  product_name_lenght TEXT, product_description_lenght TEXT,
  product_photos_qty TEXT, product_weight_g TEXT,
  product_length_cm TEXT, product_height_cm TEXT, product_width_cm TEXT
);
CREATE TABLE IF NOT EXISTS staging.olist_sellers_raw (
  seller_id TEXT, seller_zip_code_prefix TEXT, seller_city TEXT, seller_state TEXT
);
CREATE TABLE IF NOT EXISTS staging.product_category_translation_raw (
  product_category_name TEXT, product_category_name_english TEXT
);

CREATE TABLE IF NOT EXISTS audit.dataset_loads (
  load_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_name TEXT NOT NULL,
  started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  finished_at TIMESTAMPTZ,
  status TEXT NOT NULL CHECK (status IN ('running','succeeded','failed')),
  row_counts JSONB NOT NULL DEFAULT '{}'::jsonb,
  source_manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
  snapshot_sha256 CHAR(64),
  notes TEXT
);
CREATE TABLE IF NOT EXISTS audit.dataset_load_events (
  event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  load_id BIGINT NOT NULL REFERENCES audit.dataset_loads(load_id),
  old_status TEXT NOT NULL,
  new_status TEXT NOT NULL,
  changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  event_note TEXT
);

CREATE OR REPLACE FUNCTION audit.capture_dataset_load_status_change()
RETURNS TRIGGER AS $$
BEGIN
  IF OLD.status IS DISTINCT FROM NEW.status THEN
    INSERT INTO audit.dataset_load_events (load_id, old_status, new_status, event_note)
    VALUES (NEW.load_id, OLD.status, NEW.status, NEW.notes);
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_dataset_load_status_change ON audit.dataset_loads;
CREATE TRIGGER trg_dataset_load_status_change
AFTER UPDATE OF status ON audit.dataset_loads
FOR EACH ROW EXECUTE FUNCTION audit.capture_dataset_load_status_change();

CREATE TABLE IF NOT EXISTS core.customers (
  customer_sk BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  customer_unique_id VARCHAR(64) NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS core.customer_accounts (
  customer_id VARCHAR(64) PRIMARY KEY,
  customer_sk BIGINT NOT NULL REFERENCES core.customers(customer_sk),
  zip_code_prefix VARCHAR(8),
  city TEXT,
  state CHAR(2)
);
CREATE TABLE IF NOT EXISTS core.sellers (
  seller_id VARCHAR(64) PRIMARY KEY,
  zip_code_prefix VARCHAR(8),
  city TEXT,
  state CHAR(2)
);
CREATE TABLE IF NOT EXISTS core.product_categories (
  category_code TEXT PRIMARY KEY,
  category_name_english TEXT
);
CREATE TABLE IF NOT EXISTS core.products (
  product_id VARCHAR(64) PRIMARY KEY,
  category_code TEXT REFERENCES core.product_categories(category_code),
  name_length SMALLINT,
  description_length INTEGER,
  photos_qty SMALLINT,
  weight_g NUMERIC(12,2),
  length_cm NUMERIC(10,2),
  height_cm NUMERIC(10,2),
  width_cm NUMERIC(10,2)
);
CREATE TABLE IF NOT EXISTS core.orders (
  order_id VARCHAR(64) PRIMARY KEY,
  customer_id VARCHAR(64) NOT NULL REFERENCES core.customer_accounts(customer_id),
  order_status VARCHAR(32) NOT NULL,
  purchase_timestamp TIMESTAMP NOT NULL,
  approved_at TIMESTAMP,
  delivered_carrier_at TIMESTAMP,
  delivered_customer_at TIMESTAMP,
  estimated_delivery_at TIMESTAMP
);
CREATE TABLE IF NOT EXISTS core.order_items (
  order_id VARCHAR(64) NOT NULL REFERENCES core.orders(order_id),
  order_item_id SMALLINT NOT NULL CHECK (order_item_id > 0),
  product_id VARCHAR(64) NOT NULL REFERENCES core.products(product_id),
  seller_id VARCHAR(64) NOT NULL REFERENCES core.sellers(seller_id),
  shipping_limit_at TIMESTAMP,
  price_brl NUMERIC(14,2) NOT NULL CHECK (price_brl >= 0),
  freight_value_brl NUMERIC(14,2) NOT NULL CHECK (freight_value_brl >= 0),
  PRIMARY KEY (order_id, order_item_id)
);
CREATE TABLE IF NOT EXISTS core.order_payments (
  order_id VARCHAR(64) NOT NULL REFERENCES core.orders(order_id),
  payment_sequential SMALLINT NOT NULL CHECK (payment_sequential > 0),
  payment_type VARCHAR(40) NOT NULL,
  installments SMALLINT NOT NULL CHECK (installments >= 0),
  payment_value_brl NUMERIC(14,2) NOT NULL CHECK (payment_value_brl >= 0),
  PRIMARY KEY (order_id, payment_sequential)
);
-- review_id is intentionally not unique: the source contains repeated review IDs.
-- Preserve every source row with a warehouse surrogate key instead of discarding it.
CREATE TABLE IF NOT EXISTS core.order_reviews (
  review_row_sk BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_review_id VARCHAR(64),
  order_id VARCHAR(64) NOT NULL REFERENCES core.orders(order_id),
  review_score SMALLINT CHECK (review_score BETWEEN 1 AND 5),
  comment_title TEXT,
  comment_message TEXT,
  review_created_at TIMESTAMP,
  review_answered_at TIMESTAMP
);
-- Aggregate the million-row point source to one ZIP-prefix dimension to keep core compact.
-- Coordinates are arithmetic means of source points; city/state labels are modal values.
CREATE TABLE IF NOT EXISTS core.zip_geolocation (
  zip_code_prefix VARCHAR(8) PRIMARY KEY,
  mean_latitude NUMERIC(10,7),
  mean_longitude NUMERIC(10,7),
  modal_city TEXT,
  modal_state CHAR(2),
  source_point_count BIGINT NOT NULL CHECK (source_point_count > 0),
  CHECK (mean_latitude IS NULL OR mean_latitude BETWEEN -90 AND 90),
  CHECK (mean_longitude IS NULL OR mean_longitude BETWEEN -180 AND 180)
);

CREATE INDEX IF NOT EXISTS ix_customer_accounts_customer_sk ON core.customer_accounts(customer_sk);
CREATE INDEX IF NOT EXISTS ix_orders_customer_purchase ON core.orders(customer_id, purchase_timestamp);
CREATE INDEX IF NOT EXISTS ix_orders_purchase_timestamp ON core.orders(purchase_timestamp);
CREATE INDEX IF NOT EXISTS ix_orders_status_estimated ON core.orders(order_status, estimated_delivery_at);
CREATE INDEX IF NOT EXISTS ix_order_items_product ON core.order_items(product_id);
CREATE INDEX IF NOT EXISTS ix_order_items_seller ON core.order_items(seller_id);
CREATE INDEX IF NOT EXISTS ix_order_payments_type ON core.order_payments(payment_type);
CREATE INDEX IF NOT EXISTS ix_order_reviews_order ON core.order_reviews(order_id);
CREATE INDEX IF NOT EXISTS ix_products_category ON core.products(category_code);
CREATE INDEX IF NOT EXISTS ix_zip_geolocation_state ON core.zip_geolocation(modal_state);

COMMENT ON TABLE core.customers IS 'Deduplicated person-level customer identity, keyed by source customer_unique_id.';
COMMENT ON TABLE core.customer_accounts IS 'Source customer_id is an order-scoped account/location key and can map to a person-level customer.';
COMMENT ON TABLE core.order_reviews IS 'One row per source review record; source review_id is not assumed unique.';
COMMENT ON TABLE core.zip_geolocation IS 'ZIP-prefix aggregate from repeated source points: mean coordinates, modal city/state, and source point count.';
