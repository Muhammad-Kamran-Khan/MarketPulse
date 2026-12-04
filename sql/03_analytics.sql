CREATE OR REPLACE VIEW analytics.v_order_economics AS
WITH item_totals AS (
  SELECT order_id, COUNT(*)::BIGINT AS item_lines,
         SUM(price_brl)::NUMERIC(16,2) AS merchandise_value_brl,
         SUM(freight_value_brl)::NUMERIC(16,2) AS freight_value_brl
  FROM core.order_items GROUP BY order_id
), payment_totals AS (
  SELECT order_id, SUM(payment_value_brl)::NUMERIC(16,2) AS paid_value_brl,
         COUNT(*)::BIGINT AS payment_count
  FROM core.order_payments GROUP BY order_id
), review_totals AS (
  SELECT order_id, AVG(review_score)::NUMERIC(5,2) AS average_review_score,
         COUNT(review_score)::BIGINT AS review_count
  FROM core.order_reviews GROUP BY order_id
)
SELECT o.order_id, o.customer_id, ca.customer_sk, o.order_status,
       o.purchase_timestamp, o.delivered_customer_at, o.estimated_delivery_at,
       CASE WHEN o.delivered_customer_at IS NOT NULL AND o.estimated_delivery_at IS NOT NULL
            THEN o.delivered_customer_at <= o.estimated_delivery_at END AS delivered_on_time,
       CASE WHEN o.delivered_customer_at IS NOT NULL AND o.estimated_delivery_at IS NOT NULL
            THEN EXTRACT(EPOCH FROM (o.delivered_customer_at - o.estimated_delivery_at))/3600.0 END
            AS delivery_delta_hours,
       COALESCE(i.item_lines, 0) AS item_lines,
       COALESCE(i.merchandise_value_brl, 0)::NUMERIC(16,2) AS merchandise_value_brl,
       COALESCE(i.freight_value_brl, 0)::NUMERIC(16,2) AS freight_value_brl,
       COALESCE(p.paid_value_brl, 0)::NUMERIC(16,2) AS paid_value_brl,
       COALESCE(p.payment_count, 0) AS payment_count,
       r.average_review_score, COALESCE(r.review_count, 0) AS review_count
FROM core.orders o
JOIN core.customer_accounts ca ON ca.customer_id = o.customer_id
LEFT JOIN item_totals i ON i.order_id = o.order_id
LEFT JOIN payment_totals p ON p.order_id = o.order_id
LEFT JOIN review_totals r ON r.order_id = o.order_id;

CREATE OR REPLACE VIEW analytics.v_monthly_commerce AS
SELECT DATE_TRUNC('month', purchase_timestamp)::DATE AS purchase_month,
       COUNT(*)::BIGINT AS orders,
       COUNT(*) FILTER (WHERE order_status = 'delivered')::BIGINT AS delivered_orders,
       COUNT(*) FILTER (WHERE order_status = 'canceled')::BIGINT AS canceled_orders,
       SUM(merchandise_value_brl)::NUMERIC(18,2) AS merchandise_value_brl,
       SUM(freight_value_brl)::NUMERIC(18,2) AS freight_value_brl,
       SUM(paid_value_brl)::NUMERIC(18,2) AS payment_value_brl
FROM analytics.v_order_economics
GROUP BY 1;

CREATE OR REPLACE VIEW analytics.v_delivery_review_comparison AS
SELECT CASE WHEN delivered_on_time THEN 'on_time' ELSE 'late' END AS delivery_group,
       COUNT(*)::BIGINT AS delivered_orders,
       COUNT(average_review_score)::BIGINT AS reviewed_orders,
       AVG(average_review_score)::NUMERIC(5,2) AS average_review_score,
       PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY delivery_delta_hours)::NUMERIC(12,2)
         AS median_delivery_delta_hours
FROM analytics.v_order_economics
WHERE order_status = 'delivered'
  AND delivered_on_time IS NOT NULL
GROUP BY 1;

CREATE OR REPLACE VIEW analytics.v_customer_retention AS
WITH customer_orders AS (
  SELECT customer_sk, COUNT(*)::BIGINT AS order_count,
         MIN(purchase_timestamp) AS first_order_at,
         MAX(purchase_timestamp) AS last_order_at
  FROM analytics.v_order_economics
  GROUP BY customer_sk
)
SELECT customer_sk, order_count, first_order_at, last_order_at,
       (order_count > 1) AS is_repeat_customer
FROM customer_orders;

CREATE OR REPLACE VIEW analytics.v_category_performance AS
SELECT COALESCE(pc.category_name_english, p.category_code, 'unknown') AS category,
       COUNT(*)::BIGINT AS item_count,
       COUNT(DISTINCT oi.order_id)::BIGINT AS order_count,
       SUM(oi.price_brl)::NUMERIC(18,2) AS merchandise_value_brl,
       SUM(oi.freight_value_brl)::NUMERIC(18,2) AS freight_value_brl
FROM core.order_items oi
JOIN core.products p ON p.product_id = oi.product_id
LEFT JOIN core.product_categories pc ON pc.category_code = p.category_code
GROUP BY 1;

CREATE OR REPLACE VIEW analytics.v_payment_mix AS
SELECT payment_type, COUNT(*)::BIGINT AS payment_records,
       COUNT(DISTINCT order_id)::BIGINT AS orders,
       SUM(payment_value_brl)::NUMERIC(18,2) AS payment_value_brl,
       AVG(installments)::NUMERIC(8,2) AS average_installments
FROM core.order_payments
GROUP BY payment_type;

CREATE OR REPLACE VIEW analytics.v_seller_performance AS
SELECT oi.seller_id, s.city, s.state,
       COUNT(DISTINCT oi.order_id)::BIGINT AS orders,
       COUNT(*)::BIGINT AS items_sold,
       SUM(oi.price_brl)::NUMERIC(18,2) AS merchandise_value_brl,
       SUM(oi.freight_value_brl)::NUMERIC(18,2) AS freight_value_brl,
       AVG(EXTRACT(EPOCH FROM (o.delivered_customer_at - o.purchase_timestamp))/86400.0)
         FILTER (WHERE o.order_status = 'delivered' AND o.delivered_customer_at IS NOT NULL)
         AS average_purchase_to_delivery_days
FROM core.order_items oi
JOIN core.sellers s ON s.seller_id = oi.seller_id
JOIN core.orders o ON o.order_id = oi.order_id
GROUP BY oi.seller_id, s.city, s.state;


-- Window-function analysis: month-over-month change and three-observed-month moving average.
CREATE OR REPLACE VIEW analytics.v_monthly_commerce_trends AS
SELECT purchase_month, orders, delivered_orders, canceled_orders,
       merchandise_value_brl, freight_value_brl, payment_value_brl,
       LAG(merchandise_value_brl) OVER (ORDER BY purchase_month) AS previous_month_merchandise_value_brl,
       merchandise_value_brl - LAG(merchandise_value_brl) OVER (ORDER BY purchase_month)
         AS month_over_month_change_brl,
       AVG(merchandise_value_brl) OVER (
         ORDER BY purchase_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
       )::NUMERIC(18,2) AS moving_3_month_merchandise_value_brl,
       SUM(merchandise_value_brl) OVER (ORDER BY purchase_month) AS cumulative_merchandise_value_brl
FROM analytics.v_monthly_commerce;

-- RFM segmentation is descriptive and relative to the latest purchase date in this dataset snapshot.
CREATE OR REPLACE VIEW analytics.v_customer_rfm AS
WITH as_of_date AS (
  SELECT MAX(purchase_timestamp)::DATE AS snapshot_date FROM core.orders
), customer_metrics AS (
  SELECT e.customer_sk, COUNT(*)::BIGINT AS frequency,
         MAX(e.purchase_timestamp)::DATE AS last_purchase_date,
         SUM(e.merchandise_value_brl)::NUMERIC(18,2) AS merchandise_value_brl
  FROM analytics.v_order_economics e
  GROUP BY e.customer_sk
), scored AS (
  SELECT cm.customer_sk, (a.snapshot_date - cm.last_purchase_date)::INTEGER AS recency_days,
         cm.frequency, cm.merchandise_value_brl,
         NTILE(5) OVER (ORDER BY (a.snapshot_date - cm.last_purchase_date) DESC) AS recency_score,
         NTILE(5) OVER (ORDER BY cm.frequency ASC) AS frequency_score,
         NTILE(5) OVER (ORDER BY cm.merchandise_value_brl ASC) AS monetary_score
  FROM customer_metrics cm CROSS JOIN as_of_date a
)
SELECT customer_sk, recency_days, frequency, merchandise_value_brl,
       recency_score, frequency_score, monetary_score,
       (recency_score + frequency_score + monetary_score) AS rfm_score
FROM scored;

CREATE OR REPLACE VIEW analytics.v_category_ranked AS
SELECT category, item_count, order_count, merchandise_value_brl, freight_value_brl,
       DENSE_RANK() OVER (ORDER BY merchandise_value_brl DESC) AS merchandise_value_rank
FROM analytics.v_category_performance;

-- A physical summary for repeated time-series reads. Refresh after each successful core load.
CREATE MATERIALIZED VIEW IF NOT EXISTS analytics.mv_monthly_commerce_summary AS
SELECT * FROM analytics.v_monthly_commerce
WITH NO DATA;
