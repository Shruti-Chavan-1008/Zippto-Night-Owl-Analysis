-- 03_unit_economics.sql : contribution-margin waterfall and breakdowns (since launch unless stated)

-- @query UE01_waterfall_night_vs_day
WITH agg AS (
  SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period, count(*) AS orders,
         sum(gmv) AS gmv, sum(discount) AS discount, sum(refund_gmv) AS refunds,
         sum(net_revenue) AS net_revenue, sum(rider_cost) AS rider_cost, sum(packaging_cost) AS packaging,
         sum(store_cost_alloc) AS store_cost_allocated
  FROM orders_cm WHERE since_launch GROUP BY 1),
idle AS (SELECT COALESCE(sum(store_cost), 0) AS idle_store_cost FROM store_night_cost WHERE n_orders = 0)
SELECT a.*, CASE WHEN period = 'Night' THEN i.idle_store_cost ELSE 0 END AS idle_store_cost,
       a.net_revenue - a.rider_cost - a.packaging - a.store_cost_allocated
         - CASE WHEN period = 'Night' THEN i.idle_store_cost ELSE 0 END AS contribution_margin
FROM agg a CROSS JOIN idle i ORDER BY period DESC;

-- @query UE02_cm_by_city_night_vs_day
SELECT o.city, CASE WHEN o.is_night THEN 'Night' ELSE 'Day' END AS period, count(*) AS orders,
       sum(o.variable_cm) - CASE WHEN o.is_night THEN max(c.fixed) ELSE 0 END AS contribution_margin,
       (sum(o.variable_cm) - CASE WHEN o.is_night THEN max(c.fixed) ELSE 0 END) / count(*) AS cm_per_order
FROM orders_cm o
LEFT JOIN (SELECT city, sum(store_cost) AS fixed FROM store_night_cost GROUP BY city) c ON c.city = o.city
WHERE o.since_launch GROUP BY o.city, o.is_night ORDER BY o.city, period;

-- @query UE03_cm_by_hour
SELECT hr AS hour, count(*) AS orders, sum(net_revenue) AS net_revenue, sum(rider_cost) AS rider_cost,
       sum(packaging_cost) AS packaging, sum(store_cost_alloc) AS store_cost_allocated, sum(cm) AS contribution_margin,
       sum(cm) / count(*) AS cm_per_order
FROM orders_cm WHERE since_launch GROUP BY hr ORDER BY hr;

-- @query UE04_night_cm_by_store
WITH v AS (SELECT store_id, count(*) AS orders, sum(variable_cm) AS variable_cm FROM orders_cm WHERE since_launch AND is_night GROUP BY 1),
     c AS (SELECT store_id, city, sum(store_cost) AS fixed_store_cost, sum(n_orders) AS check_orders,
                  count(*) FILTER (WHERE n_orders = 0) AS idle_store_nights FROM store_night_cost GROUP BY 1, 2)
SELECT c.store_id, c.city, COALESCE(v.orders, 0) AS night_orders, c.idle_store_nights, c.fixed_store_cost,
       COALESCE(v.variable_cm, 0) - c.fixed_store_cost AS contribution_margin,
       (COALESCE(v.variable_cm, 0) - c.fixed_store_cost) / NULLIF(v.orders, 0) AS cm_per_order
FROM c LEFT JOIN v USING (store_id) ORDER BY cm_per_order;

-- @query UE05_cm_by_week_all_weeks
SELECT week_no, count(*) AS orders, sum(cm) AS contribution_margin, sum(cm) / count(*) AS cm_per_order,
       sum(cm) FILTER (WHERE is_night) AS night_cm
FROM orders_cm GROUP BY week_no ORDER BY week_no;

-- @query UE06_cost_reconciliation_night_store_cost
SELECT (SELECT count(DISTINCT store_id) FROM store_night_cost) AS night_stores,
       (SELECT count(DISTINCT night_date) FROM store_night_cost) AS nights,
       (SELECT sum(store_cost) FROM store_night_cost) AS cost_sheet_total,
       (SELECT sum(store_cost_alloc) FROM orders_cm WHERE since_launch)
         + (SELECT COALESCE(sum(store_cost), 0) FROM store_night_cost WHERE n_orders = 0) AS allocated_plus_idle,
       (SELECT count(*) FROM store_night_cost WHERE n_orders = 0) AS idle_store_nights;
