-- =====================================================================================================
-- 00_clean_views.sql  -  INDEPENDENT SQL re-implementation of the cleaning + unit-economics base.
-- Reads the RAW csv files directly (DuckDB). Nothing here depends on the Python cleaning code, so the
-- answers in 02/03/04 are a genuine second opinion on the pandas results.
-- Run from the project root (paths are relative).   Business definitions are written out in the SQL:
--   night = IST hour 0..3 ; launch = 2026-09-28 00:00 IST ; week 1 starts Monday 2026-08-03
-- =====================================================================================================

CREATE OR REPLACE VIEW raw_orders AS
SELECT * FROM read_csv('data/raw/orders.csv', header = true, all_varchar = true);

CREATE OR REPLACE VIEW raw_stores AS
SELECT store_id, city, lower(night_enabled) = 'true' AS night_enabled
FROM read_csv('data/raw/stores.csv', header = true, all_varchar = true);

CREATE OR REPLACE VIEW raw_experiment AS
SELECT customer_id, experiment_group, assigned_at
FROM read_csv('data/raw/experiment_assignment.csv', header = true, all_varchar = true);

CREATE OR REPLACE VIEW raw_customers AS
SELECT customer_id, city, CAST(signup_date AS DATE) AS signup_date
FROM read_csv('data/raw/customers.csv', header = true, all_varchar = true);

CREATE OR REPLACE VIEW cost_rider AS
SELECT CAST(hour AS INTEGER) AS hr, CAST(rider_cost_per_order AS DOUBLE) AS rider_cost
FROM read_csv('data/raw/cost_rider_by_hour.csv', header = true, all_varchar = true);

CREATE OR REPLACE VIEW cost_params AS
SELECT gross_margin_on_goods AS gm, packaging_cost_per_order AS pack,
       night_store_cost_per_store_per_night_inr AS store_cost
FROM read_json_auto('data/raw/cost_sheet.json');

-- Step 1+2: standardise city, convert timestamps to IST (legacy_pos / trailing Z = UTC -> +330 minutes)
CREATE OR REPLACE VIEW stg_orders AS
SELECT
    order_id, customer_id, store_id, rider_id,
    CASE lower(trim(city))
        WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
        WHEN 'mumbai'    THEN 'Mumbai'    WHEN 'bombay'    THEN 'Mumbai'
        WHEN 'gurugram'  THEN 'Gurugram'  WHEN 'gurgaon'   THEN 'Gurugram'
        WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd'       THEN 'Hyderabad'
    END AS city,
    created_at AS created_at_raw,
    source_system,
    created_at LIKE '%Z' AS is_utc_stamped,
    CASE WHEN created_at LIKE '%Z'
         THEN CAST(replace(replace(created_at, 'T', ' '), 'Z', '') AS TIMESTAMP) + INTERVAL 330 MINUTE
         ELSE CAST(created_at AS TIMESTAMP) END AS created_at_ist,
    status,
    CAST(gmv AS DOUBLE) AS gmv,
    CAST(discount AS DOUBLE) AS discount,
    CAST(delivery_fee AS DOUBLE) AS delivery_fee,
    CASE WHEN promo_code IS NULL OR trim(promo_code) = '' THEN 'NONE' ELSE promo_code END AS promo_code,   -- (DuckDB reads blank csv cells as NULL)
    CAST(promised_minutes AS INTEGER) AS promised_minutes,
    CAST(NULLIF(delivered_minutes, '') AS DOUBLE) AS delivered_minutes,
    lower(is_test) = 'true' AS is_test
FROM raw_orders;

-- Step 3: duplicates. Business key = order_id; keep one row (prefer the app row)
CREATE OR REPLACE VIEW dedup_orders AS
SELECT * EXCLUDE (rn) FROM (
    SELECT *, row_number() OVER (
        PARTITION BY order_id
        ORDER BY CASE WHEN source_system = 'app' THEN 0 ELSE 1 END, created_at_raw) AS rn
    FROM stg_orders)
WHERE rn = 1;

-- Refund rows ('-R' ids) linked to the ORIGINAL order id
CREATE OR REPLACE VIEW refunds AS
SELECT regexp_replace(order_id, '-R$', '') AS original_order_id, -gmv AS refund_gmv
FROM dedup_orders
WHERE status = 'REFUNDED' AND NOT is_test;

-- Cleaned DELIVERED orders with all analysis columns
CREATE OR REPLACE VIEW orders_f AS
SELECT
    d.order_id, d.customer_id, d.store_id, d.city, d.created_at_ist, d.gmv, d.discount, d.delivery_fee,
    d.promised_minutes, d.delivered_minutes,
    CAST(d.created_at_ist AS DATE) AS order_date,
    hour(d.created_at_ist) AS hr,
    hour(d.created_at_ist) < 4 AS is_night,
    d.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' AS since_launch,
    CAST(date_diff('day', DATE '2026-08-03', CAST(d.created_at_ist AS DATE)) // 7 AS INTEGER) + 1 AS week_no,
    COALESCE(r.refund_gmv, 0) AS refund_gmv,
    p.gm * (d.gmv - d.discount) + d.delivery_fee AS net_revenue,
    rc.rider_cost,
    p.pack AS packaging_cost,
    d.delivered_minutes <= d.promised_minutes AS on_time,
    s.night_enabled,
    COALESCE(e.experiment_group, 'not_in_experiment') AS experiment_group
FROM dedup_orders d
CROSS JOIN cost_params p
LEFT JOIN refunds r      ON r.original_order_id = d.order_id
LEFT JOIN cost_rider rc  ON rc.hr = hour(d.created_at_ist)
LEFT JOIN raw_stores s   ON s.store_id = d.store_id
LEFT JOIN raw_experiment e ON e.customer_id = d.customer_id
WHERE d.status = 'DELIVERED' AND NOT d.is_test;

-- Store-nights: every night-enabled store x every night from launch to the last data date (zero-order nights included)
CREATE OR REPLACE VIEW store_nights AS
SELECT s.store_id, s.city, CAST(n.d AS DATE) AS night_date
FROM raw_stores s
CROSS JOIN (SELECT unnest(generate_series(DATE '2026-09-28', (SELECT max(order_date) FROM orders_f), INTERVAL 1 DAY)) AS d) n
WHERE s.night_enabled;

CREATE OR REPLACE VIEW night_counts AS
SELECT store_id, order_date AS night_date, count(*) AS n_orders
FROM orders_f
WHERE is_night AND since_launch AND night_enabled
GROUP BY 1, 2;

CREATE OR REPLACE VIEW store_night_cost AS
SELECT sn.store_id, sn.city, sn.night_date,
       CAST(date_diff('day', DATE '2026-08-03', sn.night_date) // 7 AS INTEGER) + 1 AS week_no,
       COALESCE(nc.n_orders, 0) AS n_orders, p.store_cost
FROM store_nights sn
LEFT JOIN night_counts nc ON nc.store_id = sn.store_id AND nc.night_date = sn.night_date
CROSS JOIN cost_params p;

-- Orders with allocated night store cost (store-night cost / that store-night's orders) and contribution margin
CREATE OR REPLACE VIEW orders_cm AS
SELECT o.*,
       CASE WHEN o.is_night AND o.since_launch AND o.night_enabled AND c.n_orders > 0
            THEN c.store_cost / c.n_orders ELSE 0 END AS store_cost_alloc,
       o.net_revenue - o.rider_cost - o.packaging_cost AS variable_cm,
       o.net_revenue - o.rider_cost - o.packaging_cost
         - CASE WHEN o.is_night AND o.since_launch AND o.night_enabled AND c.n_orders > 0
                THEN c.store_cost / c.n_orders ELSE 0 END AS cm
FROM orders_f o
LEFT JOIN store_night_cost c ON c.store_id = o.store_id AND c.night_date = o.order_date;
