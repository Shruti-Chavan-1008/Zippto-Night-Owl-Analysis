-- 02_business_questions.sql : the 12 questions, answered in SQL (DuckDB) from the views in 00_clean_views.sql
-- Definitions: cleaned = delivered, de-duplicated, test orders removed, city fixed, IST timestamps.
--              since launch = created_at_ist >= 2026-09-28 00:00 ; night = IST hour 0-3 ; refunds linked by order_id

-- @query Q1
-- Delivered orders after cleaning, all 16 weeks
SELECT count(*) AS delivered_orders FROM orders_f;

-- @query Q2
-- Net GMV (GMV minus linked refunds) by city since launch, ranked
SELECT city,
       sum(gmv) - sum(refund_gmv) AS net_gmv,
       rank() OVER (ORDER BY sum(gmv) - sum(refund_gmv) DESC) AS rank
FROM orders_f WHERE since_launch
GROUP BY city ORDER BY net_gmv DESC;

-- @query Q3
-- Night share of delivered orders since launch
SELECT count(*) FILTER (WHERE is_night) AS night_orders,
       count(*) AS total_orders,
       100.0 * count(*) FILTER (WHERE is_night) / count(*) AS night_share_pct
FROM orders_f WHERE since_launch;

-- @query Q4
-- Average order value (GMV) night vs day since launch
SELECT avg(gmv) FILTER (WHERE is_night) AS night_aov,
       avg(gmv) FILTER (WHERE NOT is_night) AS day_aov
FROM orders_f WHERE since_launch;

-- @query Q5
-- On-time % (delivered_minutes <= promised_minutes) since launch
SELECT 100.0 * avg(CAST(on_time AS DOUBLE)) FILTER (WHERE is_night) AS night_on_time_pct,
       100.0 * avg(CAST(on_time AS DOUBLE)) FILTER (WHERE NOT is_night) AS day_on_time_pct
FROM orders_f WHERE since_launch;

-- @query Q6
-- Contribution margin per order. CM = 22% x (GMV - discount) + delivery fee - rider - packaging - night store cost.
-- Night store cost = ALL night-enabled store-nights (including zero-order ones) taken from store_night_cost.
WITH agg AS (
    SELECT is_night, count(*) AS n, sum(variable_cm) AS v FROM orders_cm WHERE since_launch GROUP BY is_night),
fixed AS (SELECT sum(store_cost) AS c FROM store_night_cost)
SELECT max(CASE WHEN is_night THEN (v - (SELECT c FROM fixed)) / n END) AS night_cm_per_order,
       max(CASE WHEN NOT is_night THEN v / n END) AS day_cm_per_order,
       max(CASE WHEN is_night THEN v - (SELECT c FROM fixed) END) AS night_cm_total,
       max(CASE WHEN NOT is_night THEN v END) AS day_cm_total
FROM agg;

-- @query Q7
-- Night CM per order by city (most negative first)
WITH v AS (SELECT city, count(*) AS n, sum(variable_cm) AS v FROM orders_cm WHERE since_launch AND is_night GROUP BY city),
     c AS (SELECT city, sum(store_cost) AS c FROM store_night_cost GROUP BY city)
SELECT v.city, (v.v - COALESCE(c.c, 0)) / v.n AS night_cm_per_order
FROM v LEFT JOIN c USING (city) ORDER BY night_cm_per_order ASC;

-- @query Q8
-- Night repeat rate: customers with >=1 night order since launch who placed 2 or more
WITH c AS (SELECT customer_id, count(*) AS n FROM orders_f WHERE is_night AND since_launch GROUP BY customer_id)
SELECT count(*) AS night_customers,
       count(*) FILTER (WHERE n >= 2) AS repeaters_2plus,
       100.0 * count(*) FILTER (WHERE n >= 2) / count(*) AS night_repeat_rate_pct
FROM c;

-- @query Q9
-- Refund rate = refunded GMV / GMV of the delivered orders (refund attributed to the ORIGINAL order's period)
SELECT 100.0 * sum(refund_gmv) FILTER (WHERE is_night) / sum(gmv) FILTER (WHERE is_night) AS night_refund_rate_pct,
       100.0 * sum(refund_gmv) FILTER (WHERE NOT is_night) / sum(gmv) FILTER (WHERE NOT is_night) AS day_refund_rate_pct,
       100.0 * avg(CAST(refund_gmv > 0 AS DOUBLE)) FILTER (WHERE is_night) AS night_refunded_order_share_pct,
       100.0 * avg(CAST(refund_gmv > 0 AS DOUBLE)) FILTER (WHERE NOT is_night) AS day_refunded_order_share_pct
FROM orders_f WHERE since_launch;

-- @query Q10
-- Duplicate order rows removed (rows beyond the first for each order_id, whole raw file)
SELECT (SELECT count(*) FROM stg_orders) - (SELECT count(*) FROM dedup_orders) AS duplicate_rows_removed;

-- @query Q11
-- Raw rows whose timestamp is stamped in UTC (trailing Z / legacy_pos)
SELECT count(*) AS raw_rows_utc FROM raw_orders WHERE created_at LIKE '%Z';

-- @query Q12
-- Night orders per ASSIGNED user since launch (zero-order users stay in the denominator) and % lift
WITH u AS (SELECT experiment_group, count(*) AS users FROM raw_experiment GROUP BY 1),
     n AS (SELECT experiment_group, count(*) AS night_orders FROM orders_f WHERE is_night AND since_launch GROUP BY 1),
     j AS (SELECT u.experiment_group, u.users, COALESCE(n.night_orders, 0) AS night_orders FROM u LEFT JOIN n USING (experiment_group))
SELECT max(CASE WHEN experiment_group = 'free_delivery' THEN night_orders * 1.0 / users END) AS free_delivery_night_orders_per_user,
       max(CASE WHEN experiment_group = 'control' THEN night_orders * 1.0 / users END) AS control_night_orders_per_user,
       100.0 * (max(CASE WHEN experiment_group = 'free_delivery' THEN night_orders * 1.0 / users END)
              / max(CASE WHEN experiment_group = 'control' THEN night_orders * 1.0 / users END) - 1) AS lift_pct,
       max(CASE WHEN experiment_group = 'free_delivery' THEN users END) AS free_delivery_users,
       max(CASE WHEN experiment_group = 'control' THEN users END) AS control_users,
       max(CASE WHEN experiment_group = 'free_delivery' THEN night_orders END) AS free_delivery_night_orders,
       max(CASE WHEN experiment_group = 'control' THEN night_orders END) AS control_night_orders
FROM j;
