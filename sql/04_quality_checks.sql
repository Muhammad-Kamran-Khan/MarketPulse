-- Returns one row per check. A non-zero issue_count indicates records to investigate.
SELECT 'orders_missing_purchase_timestamp' AS check_name,
       COUNT(*)::BIGINT AS issue_count
FROM core.orders WHERE purchase_timestamp IS NULL
UNION ALL
SELECT 'delivered_orders_missing_actual_delivery', COUNT(*)::BIGINT
FROM core.orders WHERE order_status = 'delivered' AND delivered_customer_at IS NULL
UNION ALL
SELECT 'delivered_before_purchase', COUNT(*)::BIGINT
FROM core.orders WHERE delivered_customer_at < purchase_timestamp
UNION ALL
SELECT 'estimated_delivery_before_purchase', COUNT(*)::BIGINT
FROM core.orders WHERE estimated_delivery_at < purchase_timestamp
UNION ALL
SELECT 'items_without_payment_record', COUNT(*)::BIGINT
FROM core.orders o WHERE EXISTS (SELECT 1 FROM core.order_items i WHERE i.order_id=o.order_id)
  AND NOT EXISTS (SELECT 1 FROM core.order_payments p WHERE p.order_id=o.order_id)
UNION ALL
SELECT 'orders_with_multiple_review_rows', COUNT(*)::BIGINT
FROM (SELECT order_id FROM core.order_reviews GROUP BY order_id HAVING COUNT(*)>1) q;
