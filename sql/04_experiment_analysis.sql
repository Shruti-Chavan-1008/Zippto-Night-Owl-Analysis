-- 04_experiment_analysis.sql : point estimates by experiment group (tests/CIs are done in Python - see experiment_analysis.py)
-- Denominator = ALL assigned users (raw_experiment), including users with zero orders.

-- @query EX01_group_sizes
SELECT experiment_group, count(*) AS assigned_users FROM raw_experiment GROUP BY 1 ORDER BY 1;

-- @query EX02_city_balance
SELECT c.city, e.experiment_group, count(*) AS users
FROM raw_experiment e JOIN raw_customers c USING (customer_id) GROUP BY 1, 2 ORDER BY 1, 2;

-- @query EX03_outcomes_per_assigned_user
WITH u AS (SELECT customer_id, experiment_group FROM raw_experiment),
o AS (SELECT customer_id, count(*) AS orders, count(*) FILTER (WHERE is_night) AS night_orders,
             sum(cm) AS cm, sum(variable_cm) AS variable_cm, avg(gmv) AS aov_user
      FROM orders_cm WHERE since_launch GROUP BY customer_id)
SELECT u.experiment_group, count(*) AS assigned_users,
       avg(CAST(COALESCE(o.orders, 0) > 0 AS DOUBLE)) AS conversion_rate,
       avg(CAST(COALESCE(o.night_orders, 0) > 0 AS DOUBLE)) AS night_conversion_rate,
       avg(COALESCE(o.orders, 0)) AS orders_per_user,
       avg(COALESCE(o.night_orders, 0)) AS night_orders_per_user,
       avg(COALESCE(o.cm, 0)) AS cm_per_user,
       avg(COALESCE(o.variable_cm, 0)) AS variable_cm_per_user,
       sum(COALESCE(o.cm, 0)) AS group_cm
FROM u LEFT JOIN o USING (customer_id) GROUP BY u.experiment_group ORDER BY 1;

-- @query EX04_aov_by_group
SELECT experiment_group, avg(gmv) AS aov_all, avg(gmv) FILTER (WHERE is_night) AS aov_night
FROM orders_f WHERE since_launch GROUP BY 1 ORDER BY 1;

-- @query EX05_weekly_night_orders_per_user
WITH u AS (SELECT experiment_group, count(*) AS users FROM raw_experiment GROUP BY 1)
SELECT o.week_no, o.experiment_group, count(*) AS night_orders, count(*) * 1.0 / max(u.users) AS night_orders_per_user
FROM orders_f o JOIN u USING (experiment_group)
WHERE o.since_launch AND o.is_night GROUP BY 1, 2 ORDER BY 1, 2;

-- @query EX06_night_fee_compliance
SELECT experiment_group, delivery_fee, count(*) AS night_orders
FROM orders_f WHERE since_launch AND is_night GROUP BY 1, 2 ORDER BY 1, 2;
