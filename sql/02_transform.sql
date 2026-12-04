-- Full-refresh transformation from text staging to typed core tables.
-- Run in one transaction. The source tables are replaced, not incrementally merged.
TRUNCATE TABLE
  core.order_reviews, core.order_payments, core.order_items, core.orders,
  core.products, core.product_categories, core.sellers,
  core.customer_accounts, core.customers, core.zip_geolocation
RESTART IDENTITY CASCADE;

INSERT INTO core.customers (customer_unique_id)
SELECT DISTINCT NULLIF(BTRIM(customer_unique_id), '')
FROM staging.olist_customers_raw
WHERE NULLIF(BTRIM(customer_unique_id), '') IS NOT NULL;

INSERT INTO core.customer_accounts (customer_id, customer_sk, zip_code_prefix, city, state)
SELECT NULLIF(BTRIM(s.customer_id), ''), c.customer_sk,
       NULLIF(BTRIM(s.customer_zip_code_prefix), ''),
       NULLIF(BTRIM(s.customer_city), ''),
       NULLIF(BTRIM(s.customer_state), '')
FROM staging.olist_customers_raw s
JOIN core.customers c ON c.customer_unique_id = BTRIM(s.customer_unique_id);

INSERT INTO core.sellers (seller_id, zip_code_prefix, city, state)
SELECT BTRIM(seller_id), NULLIF(BTRIM(seller_zip_code_prefix), ''),
       NULLIF(BTRIM(seller_city), ''), NULLIF(BTRIM(seller_state), '')
FROM staging.olist_sellers_raw;

INSERT INTO core.product_categories (category_code, category_name_english)
SELECT category_code, MAX(category_name_english)
FROM (
  SELECT NULLIF(BTRIM(t.product_category_name), '') AS category_code,
         NULLIF(BTRIM(t.product_category_name_english), '') AS category_name_english
  FROM staging.product_category_translation_raw t
  UNION ALL
  SELECT NULLIF(BTRIM(p.product_category_name), ''), NULL::TEXT
  FROM staging.olist_products_raw p
) src
WHERE category_code IS NOT NULL
GROUP BY category_code;

INSERT INTO core.products (
  product_id, category_code, name_length, description_length, photos_qty,
  weight_g, length_cm, height_cm, width_cm
)
SELECT BTRIM(product_id), NULLIF(BTRIM(product_category_name), ''),
       NULLIF(BTRIM(product_name_lenght), '')::SMALLINT,
       NULLIF(BTRIM(product_description_lenght), '')::INTEGER,
       NULLIF(BTRIM(product_photos_qty), '')::SMALLINT,
       NULLIF(BTRIM(product_weight_g), '')::NUMERIC(12,2),
       NULLIF(BTRIM(product_length_cm), '')::NUMERIC(10,2),
       NULLIF(BTRIM(product_height_cm), '')::NUMERIC(10,2),
       NULLIF(BTRIM(product_width_cm), '')::NUMERIC(10,2)
FROM staging.olist_products_raw;

INSERT INTO core.orders (
  order_id, customer_id, order_status, purchase_timestamp, approved_at,
  delivered_carrier_at, delivered_customer_at, estimated_delivery_at
)
SELECT BTRIM(order_id), BTRIM(customer_id), BTRIM(order_status),
       BTRIM(order_purchase_timestamp)::TIMESTAMP,
       NULLIF(BTRIM(order_approved_at), '')::TIMESTAMP,
       NULLIF(BTRIM(order_delivered_carrier_date), '')::TIMESTAMP,
       NULLIF(BTRIM(order_delivered_customer_date), '')::TIMESTAMP,
       NULLIF(BTRIM(order_estimated_delivery_date), '')::TIMESTAMP
FROM staging.olist_orders_raw;

INSERT INTO core.order_items (
  order_id, order_item_id, product_id, seller_id, shipping_limit_at,
  price_brl, freight_value_brl
)
SELECT BTRIM(order_id), BTRIM(order_item_id)::SMALLINT, BTRIM(product_id), BTRIM(seller_id),
       NULLIF(BTRIM(shipping_limit_date), '')::TIMESTAMP,
       BTRIM(price)::NUMERIC(14,2), BTRIM(freight_value)::NUMERIC(14,2)
FROM staging.olist_order_items_raw;

INSERT INTO core.order_payments (
  order_id, payment_sequential, payment_type, installments, payment_value_brl
)
SELECT BTRIM(order_id), BTRIM(payment_sequential)::SMALLINT,
       COALESCE(NULLIF(BTRIM(payment_type), ''), 'not_defined'),
       BTRIM(payment_installments)::SMALLINT,
       BTRIM(payment_value)::NUMERIC(14,2)
FROM staging.olist_order_payments_raw;

INSERT INTO core.order_reviews (
  source_review_id, order_id, review_score, comment_title, comment_message,
  review_created_at, review_answered_at
)
SELECT NULLIF(BTRIM(review_id), ''), BTRIM(order_id),
       NULLIF(BTRIM(review_score), '')::SMALLINT,
       NULLIF(BTRIM(review_comment_title), ''),
       NULLIF(BTRIM(review_comment_message), ''),
       NULLIF(BTRIM(review_creation_date), '')::TIMESTAMP,
       NULLIF(BTRIM(review_answer_timestamp), '')::TIMESTAMP
FROM staging.olist_order_reviews_raw;

INSERT INTO core.zip_geolocation (
  zip_code_prefix, mean_latitude, mean_longitude, modal_city, modal_state, source_point_count
)
SELECT NULLIF(BTRIM(geolocation_zip_code_prefix), ''),
       AVG(NULLIF(BTRIM(geolocation_lat), '')::NUMERIC(10,7))::NUMERIC(10,7),
       AVG(NULLIF(BTRIM(geolocation_lng), '')::NUMERIC(10,7))::NUMERIC(10,7),
       MODE() WITHIN GROUP (ORDER BY NULLIF(BTRIM(geolocation_city), '')),
       MODE() WITHIN GROUP (ORDER BY NULLIF(BTRIM(geolocation_state), '')),
       COUNT(*)::BIGINT
FROM staging.olist_geolocation_raw
WHERE NULLIF(BTRIM(geolocation_zip_code_prefix), '') IS NOT NULL
GROUP BY NULLIF(BTRIM(geolocation_zip_code_prefix), '');

-- The source contains over a million coordinate rows. Keep the compact ZIP aggregate
-- in core and rely on the raw CSV plus its SHA-256 manifest for reproducibility.
TRUNCATE TABLE staging.olist_geolocation_raw;

ANALYZE core.customers;
ANALYZE core.customer_accounts;
ANALYZE core.sellers;
ANALYZE core.product_categories;
ANALYZE core.products;
ANALYZE core.orders;
ANALYZE core.order_items;
ANALYZE core.order_payments;
ANALYZE core.order_reviews;
ANALYZE core.zip_geolocation;
