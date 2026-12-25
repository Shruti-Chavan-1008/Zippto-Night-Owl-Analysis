-- 01_data_quality.sql : data-quality diagnostics on the RAW csv files (run after 00_clean_views.sql)

-- @query DQ01_row_counts_by_status
SELECT status, count(*) AS rows, round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS pct
FROM raw_orders GROUP BY status ORDER BY rows DESC;

-- @query DQ02_utc_vs_ist_rows
SELECT source_system, created_at LIKE '%Z' AS stamped_utc, count(*) AS rows
FROM raw_orders GROUP BY 1, 2 ORDER BY 1;

-- @query DQ03_city_spellings
SELECT city AS raw_spelling, count(*) AS rows FROM raw_orders GROUP BY 1 ORDER BY 2 DESC;

-- @query DQ04_duplicate_order_ids
SELECT count(*) AS duplicate_order_ids, sum(n) AS rows_in_duplicate_groups, sum(n - 1) AS rows_to_remove
FROM (SELECT order_id, count(*) AS n FROM raw_orders GROUP BY 1 HAVING count(*) > 1);

-- @query DQ05_timezone_evidence_cross_system_pairs
-- the same order logged in both systems: legacy clock is exactly 330 minutes behind the app clock
SELECT date_diff('minute',
         CAST(a.created_at AS TIMESTAMP),
         CAST(replace(replace(l.created_at, 'T', ' '), 'Z', '') AS TIMESTAMP)) AS legacy_minus_app_minutes,
       count(*) AS pairs
FROM (SELECT DISTINCT order_id, created_at FROM raw_orders WHERE source_system = 'app') a
JOIN (SELECT DISTINCT order_id, created_at FROM raw_orders WHERE source_system = 'legacy_pos') l USING (order_id)
GROUP BY 1;

-- @query DQ06_duplicate_groups_with_conflicting_content
SELECT count(*) AS conflicting_groups FROM (
    SELECT order_id FROM stg_orders GROUP BY order_id
    HAVING count(*) > 1 AND (count(DISTINCT created_at_ist) > 1 OR count(DISTINCT gmv) > 1 OR count(DISTINCT status) > 1
                             OR count(DISTINCT customer_id) > 1 OR count(DISTINCT store_id) > 1));

-- @query DQ07_test_orders
SELECT count(*) AS raw_test_rows, count(DISTINCT customer_id) AS distinct_test_customers, min(gmv) AS min_gmv, max(gmv) AS max_gmv
FROM stg_orders WHERE is_test;

-- @query DQ08_refund_rows_and_links
SELECT count(*) AS refund_rows_after_dedupe,
       count(DISTINCT r.original_order_id) AS distinct_original_orders,
       count(*) FILTER (WHERE o.order_id IS NULL) AS unlinked_refunds,
       round(avg(r.refund_gmv / o.gmv), 3) AS avg_refund_fraction,
       min(r.refund_gmv / o.gmv) AS min_refund_fraction, max(r.refund_gmv / o.gmv) AS max_refund_fraction
FROM refunds r LEFT JOIN orders_f o ON o.order_id = r.original_order_id;

-- @query DQ09_refund_row_time_offset_hours
-- refund rows are stamped 6h after the original order: using them for night/day would invent night orders
SELECT date_diff('hour', o.created_at_ist, rf.created_at_ist) AS hours_after_original, count(*) AS refunds
FROM dedup_orders rf JOIN dedup_orders o ON o.order_id = regexp_replace(rf.order_id, '-R$', '')
WHERE rf.status = 'REFUNDED' GROUP BY 1;

-- @query DQ10_missing_values
SELECT count(*) FILTER (WHERE promo_code = 'NONE') AS promo_blank_no_promo,
       count(*) FILTER (WHERE delivered_minutes IS NULL AND status = 'DELIVERED') AS delivered_without_minutes,
       count(*) FILTER (WHERE delivered_minutes IS NULL AND status <> 'DELIVERED') AS non_delivered_without_minutes
FROM dedup_orders;

-- @query DQ11_relationship_checks
SELECT count(*) FILTER (WHERE s.store_id IS NULL) AS unknown_store,
       count(*) FILTER (WHERE s.city <> o.city) AS city_differs_from_store_city,
       count(*) FILTER (WHERE c.customer_id IS NULL) AS unknown_customer
FROM orders_f o LEFT JOIN raw_stores s ON s.store_id = o.store_id LEFT JOIN raw_customers c ON c.customer_id = o.customer_id;

-- @query DQ12_invalid_statuses
SELECT count(*) AS invalid_status_rows FROM raw_orders WHERE status NOT IN ('DELIVERED', 'REFUNDED', 'CANCELLED');

-- @query DQ13_experiment_assignment_checks
SELECT count(*) AS assignments, count(DISTINCT customer_id) AS distinct_customers,
       count(*) - count(DISTINCT customer_id) AS duplicate_assignments,
       (SELECT count(*) FROM raw_customers c WHERE c.customer_id NOT IN (SELECT customer_id FROM raw_experiment)) AS customers_without_assignment
FROM raw_experiment;
