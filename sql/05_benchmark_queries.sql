-- Read-only benchmark workloads. Run after loading the original Olist dataset.
-- Query A: a recent order window (uses ix_orders_purchase_timestamp when selective).
SELECT o.order_status, COUNT(*) AS orders,
       AVG(EXTRACT(EPOCH FROM (o.delivered_customer_at-o.purchase_timestamp))/86400.0)
         FILTER (WHERE o.delivered_customer_at IS NOT NULL) AS avg_delivery_days
FROM core.orders o
WHERE o.purchase_timestamp >= (SELECT MAX(purchase_timestamp) - INTERVAL '14 days' FROM core.orders)
GROUP BY o.order_status;

-- Query B: customer repeat-purchase distribution.
SELECT repeat_order_count, COUNT(*) AS customers
FROM (
  SELECT customer_sk, COUNT(*)::INTEGER AS repeat_order_count
  FROM analytics.v_order_economics GROUP BY customer_sk
) c
GROUP BY repeat_order_count ORDER BY repeat_order_count;

-- Query C: category GMV and order penetration.
SELECT category, item_count, order_count, merchandise_value_brl,
       freight_value_brl
FROM analytics.v_category_performance
ORDER BY merchandise_value_brl DESC LIMIT 20;
