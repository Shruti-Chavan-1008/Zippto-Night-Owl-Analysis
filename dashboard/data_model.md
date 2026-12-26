# Power BI data model (star schema)

All files are in `dashboard/dashboard_data/` and were produced by `src/dashboard_export.py` from the validated pipeline.
Status: **the .pbix was not built here** (needs Power BI Desktop). Check your build against `expected_kpis.csv`.

## Tables
| Table | Rows | Grain | Key columns |
|-------|-----:|-------|-------------|
| `fact_orders` | 316,981 | one delivered order | order_id, customer_id, store_id, city, order_date, hour, week_no, is_night, since_launch, experiment_group, gmv, discount, delivery_fee, refund_gmv, net_gmv, net_revenue, rider_cost, packaging_cost, store_cost_allocated, contribution_margin, variable_cm, refund_adjusted_cm, promised_minutes, delivered_minutes, on_time, is_refunded |
| `fact_store_night` | 896 | night-enabled store x night | store_id, city, night_date, week_no, n_orders, store_cost, is_idle, idle_store_cost |
| `fact_refunds` | 10,005 | refund linked to original order | original_order_id, refund_gmv, refund_fraction, city, week_no, period, store_id |
| `fact_experiment_users` | 42,000 | one assigned user (zero-order users included) | customer_id, experiment_group, city, orders_since_launch, night_orders, day_orders, cm_since_launch, variable_cm_since_launch, converted, night_converted |
| `fact_experiment_week_city` | 8 weeks x 4 cities x 2 groups | week x city x group | assigned_users, orders, night_orders, cm, night_cm, vcm, night_vcm |
| `dim_city` | 4 | city | city |
| `dim_week` | 16 | week | week_no, week_start, week_label (W01..W16), phase |
| `dim_hour` | 24 | hour | hour, hour_band, hour_band_sort, is_night, period, rider_cost_per_order |
| `dim_store` | 28 | store | store_id, city, night_enabled |
| `dim_experiment_group` | 2 | group | experiment_group |
| `dim_date` | 112 | date | order_date, week_no, day_name, since_launch |
| `summary_*`, `expected_kpis` | - | reference tables for checking (do not relate) | |

## Relationships (all one-to-many, single direction, dimension -> fact)
| From (one) | To (many) |
|-----------|-----------|
| dim_city[city] | fact_orders[city], fact_store_night[city], fact_refunds[city], fact_experiment_users[city], fact_experiment_week_city[city] |
| dim_week[week_no] | fact_orders[week_no], fact_store_night[week_no], fact_refunds[week_no], fact_experiment_week_city[week_no] |
| dim_hour[hour] | fact_orders[hour] |
| dim_experiment_group[experiment_group] | fact_orders[experiment_group], fact_experiment_users[experiment_group], fact_experiment_week_city[experiment_group] |
| dim_store[store_id] | fact_orders[store_id], fact_store_night[store_id] |
| dim_date[order_date] | fact_orders[order_date] |

Use **Mark as date table** on `dim_date[order_date]`. Sort `dim_hour[hour_band]` by `hour_band_sort`, `dim_week[week_label]` by `week_no`.

## Slicers (mandatory filters; sync across pages)
City (`dim_city[city]`), Hour band (`dim_hour[hour_band]`), Week (`dim_week[week_label]`), Experiment group (`dim_experiment_group[experiment_group]`).

## Modelling notes
* **Orders belong to the original order's bucket** (night/day, week, city) - refunds never create orders.
* `fact_orders` has no experiment-group column for users outside the experiment because every customer was assigned; group value is always `control` or `free_delivery`.
* **Hour band does not apply** to `fact_store_night`, `fact_experiment_users` and `fact_experiment_week_city` (they have no hour). Store cost is therefore taken from `fact_orders[store_cost_allocated]` (which has an hour) plus idle cost from `fact_store_night` only when a night hour is in scope (see DAX).
* **Week does not apply** to `fact_experiment_users` (a whole-period user table). Use `fact_experiment_week_city` for weekly experiment visuals.
* Keep `since_launch` as a measure filter, not a slicer, for night KPIs - there are no delivered night orders before launch anyway.
