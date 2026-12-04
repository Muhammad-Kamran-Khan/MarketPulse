-- MarketPulse exploratory SQL catalogue
-- Run after `marketpulse load`. Every query is read-only.

-- 1. Monthly commerce trend: month-over-month change and moving average (window functions).
SELECT purchase_month, orders, merchandise_value_brl,
       previous_month_merchandise_value_brl, month_over_month_change_brl,
       moving_3_month_merchandise_value_brl, cumulative_merchandise_value_brl
FROM analytics.v_monthly_commerce_trends
ORDER BY purchase_month;

-- 2. Delivery punctuality and review score association (descriptive, not causal).
SELECT delivery_group, delivered_orders, reviewed_orders,
       average_review_score, median_delivery_delta_hours
FROM analytics.v_delivery_review_comparison
ORDER BY delivery_group;

-- 3. Repeat-purchase distribution at unique-person grain.
SELECT order_count, COUNT(*) AS unique_customers
FROM analytics.v_customer_retention
GROUP BY order_count
ORDER BY order_count;

-- 4. Relative RFM segment distribution.
SELECT recency_score, frequency_score, monetary_score,
       COUNT(*) AS customer_count
FROM analytics.v_customer_rfm
GROUP BY recency_score, frequency_score, monetary_score
ORDER BY recency_score, frequency_score, monetary_score;

-- 5. Product category ranking using item-level data aggregated to category grain.
SELECT category, item_count, order_count, merchandise_value_brl,
       freight_value_brl, merchandise_value_rank
FROM analytics.v_category_ranked
ORDER BY merchandise_value_rank, category
LIMIT 25;

-- 6. Payment-method mix. Payment amount is kept separate from item value.
SELECT payment_type, payment_records, orders, payment_value_brl, average_installments
FROM analytics.v_payment_mix
ORDER BY payment_value_brl DESC;

-- 7. Seller performance. Delivery duration is measured from order purchase to customer delivery.
SELECT seller_id, city, state, orders, items_sold, merchandise_value_brl,
       freight_value_brl, average_purchase_to_delivery_days
FROM analytics.v_seller_performance
ORDER BY merchandise_value_brl DESC
LIMIT 25;

-- 8. Customer order activity by state, preserving source customer-account location grain.
SELECT ca.state,
       COUNT(DISTINCT ca.customer_sk) AS unique_customers,
       COUNT(DISTINCT o.order_id) AS orders,
       SUM(oe.merchandise_value_brl) AS merchandise_value_brl
FROM core.orders o
JOIN core.customer_accounts ca ON ca.customer_id = o.customer_id
JOIN analytics.v_order_economics oe ON oe.order_id = o.order_id
GROUP BY ca.state
ORDER BY orders DESC;

-- 9. ZIP-prefix coverage: join customer account prefixes to aggregated geolocation.
SELECT ca.state,
       COUNT(DISTINCT ca.zip_code_prefix) AS customer_zip_prefixes,
       COUNT(DISTINCT zg.zip_code_prefix) AS prefixes_with_geolocation,
       ROUND(100.0 * COUNT(DISTINCT zg.zip_code_prefix)
         / NULLIF(COUNT(DISTINCT ca.zip_code_prefix), 0), 2) AS geolocation_coverage_pct
FROM core.customer_accounts ca
LEFT JOIN core.zip_geolocation zg ON zg.zip_code_prefix = ca.zip_code_prefix
GROUP BY ca.state
ORDER BY geolocation_coverage_pct DESC NULLS LAST;

-- 10. Order-level reconciliation: compare item + freight amounts with payment totals.
-- Differences are diagnostic only; timing, refunds, adjustments, and source definitions may differ.
SELECT order_id, order_status, merchandise_value_brl, freight_value_brl, paid_value_brl,
       paid_value_brl - (merchandise_value_brl + freight_value_brl) AS payment_minus_item_and_freight_brl
FROM analytics.v_order_economics
ORDER BY ABS(paid_value_brl - (merchandise_value_brl + freight_value_brl)) DESC
LIMIT 100;
