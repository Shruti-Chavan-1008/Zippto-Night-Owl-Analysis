# Building the Power BI dashboard (Power BI Desktop, Windows)

**Honest status:** no `.pbix` was generated or verified here. These steps use only the CSVs and DAX in this folder. After building, compare your cards with `dashboard_data/expected_kpis.csv`.

## 1. Load the data (Power Query)
Home -> Get data -> Text/CSV for each file in `dashboard\dashboard_data\` (or Get data -> Folder, then use the function below). Load: fact_orders, fact_store_night, fact_refunds, fact_experiment_users, fact_experiment_week_city, dim_city, dim_week, dim_hour, dim_store, dim_experiment_group, dim_date (the summary_* files are optional reference tables).

Power Query M for one table (edit the path) - use **Home -> Advanced Editor**:
```m
let
    Source = Csv.Document(File.Contents("C:\path\Zippto-Night-Owl-Analysis\dashboard\dashboard_data\fact_orders.csv"),
                [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    Typed = Table.TransformColumnTypes(Headers, {
        {"order_id", type text}, {"customer_id", type text}, {"store_id", type text}, {"city", type text},
        {"created_at_ist", type datetime}, {"order_date", type date}, {"hour", Int64.Type}, {"week_no", Int64.Type},
        {"is_night", Int64.Type}, {"since_launch", Int64.Type}, {"experiment_group", type text},
        {"gmv", type number}, {"discount", type number}, {"delivery_fee", type number}, {"refund_gmv", type number},
        {"net_gmv", type number}, {"net_revenue", type number}, {"rider_cost", type number}, {"packaging_cost", type number},
        {"store_cost_allocated", type number}, {"contribution_margin", type number}, {"variable_cm", type number},
        {"refund_adjusted_cm", type number}, {"promised_minutes", Int64.Type}, {"delivered_minutes", type number},
        {"on_time", Int64.Type}, {"is_refunded", Int64.Type}}, "en-US")
in
    Typed
```
Use the same pattern for the other tables (set dates to `type date`, ids to `type text`, numbers to `type number`/`Int64.Type`; `fact_store_night[night_date]` is a date, `dim_week[week_start]` a date). Always pass the culture `"en-US"` so decimals parse correctly on Indian/European locale machines. Do not apply any other transformation - the data is already clean.

## 2. Model
Follow `data_model.md`: create the relationships (dimension -> fact, single direction), mark `dim_date` as a date table, sort `hour_band` by `hour_band_sort` and `week_label` by `week_no`.

## 3. Measures
Add every measure from `dax_measures.md` to a `_Measures` table. Set formats: orders `#,0`; Rs `#,0` or `#,0.00`; percentages `0.00`.

## 4. Pages and visuals
**Slicers on every page (Sync slicers: View -> Sync slicers):** City, Hour band, Week (`week_label`), Experiment group.

* **Page 1 - Executive overview:** cards [Delivered Orders], [GMV], [Net GMV], [AOV], [Contribution Margin]; clustered column Night vs Day: use `dim_hour[period]` as axis with [Delivered Orders], [AOV], [CM per Order]; line: weekly [Delivered Orders] and [Contribution Margin].
* **Page 2 - Night economics:** bar [Night CM per Order] by city; column [CM per Order] by `hour_band`; stacked columns [Night Rider Cost], [Night Packaging Cost], [Night Store Cost]; table by store ([Night Orders], [Night CM], [Night CM per Order]); cards [Orders per Store-Night], [Break-even Orders per Store-Night].
* **Page 3 - Customer behaviour:** cards [Night Repeat Rate %], [Order Frequency], [AOV], [Refund Rate %]; line charts by week for orders, AOV, refund rate; column of [Night Repeat Rate %] by city.
* **Page 4 - Experiment:** cards [Night Orders Lift %], [CM per User Difference]; columns by group for [Conversion Rate %], [Night Orders per Assigned User], [CM per Assigned User]; line chart [Weekly Night Orders per User] by week and group; table from `summary_experiment_results` (p-values, CIs).

Remember: the Week slicer does not filter `fact_experiment_users` (whole-period table) and the Hour-band slicer does not filter the experiment tables.

## 5. Verification checklist (no filters selected)
Compare with `expected_kpis.csv`: Delivered Orders 316,981; Orders Since Launch 173,726; Night Order Share 16.89%; Night CM per Order -21.52; Day CM per Order 97.17; Night Repeat Rate 85.72%; Night/Day Refund Rate 2.72% / 1.81%; Night Orders Lift 14.85%. With City = Hyderabad: Night CM per Order -52.14.
If a value differs, check relationship direction/cardinality first.
