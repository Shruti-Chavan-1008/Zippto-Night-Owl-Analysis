# Code walkthrough (for the student)

Read in this order. For each file: **what / why / key code / dataset / output / question**.

## src/config.py
* **What:** one place for paths and business definitions: night = hour 0..3 IST, launch = 2026-09-28, week 1 = 2026-08-03, city alias table, hour bands, helpers that read `cost_sheet.json` and `cost_rider_by_hour.csv`.
* **Why:** if "night" were defined in five places they would drift apart. Notebooks, SQL runner, tests and reports all import these constants.
* **Key code:** `IST_OFFSET = Timedelta(5h30m)`, `CITY_ALIASES`, `hour_band()`.
* **Dataset/output:** cost files only; no output. **Question:** all.

## src/data_loader.py
* Reads raw files **without changing them**; `orders.csv` is read with `dtype=str` so that blank promo codes, timestamp text and `True/False` are preserved exactly. Used by every notebook and the pipeline.

## src/data_cleaning.py  (the most important file)
* **What:** turns raw orders into cleaned delivered orders + linked refunds + cancelled orders + removed rows + a cleaning log.
* **Key functions**
  * `standardise_city` - strip, lower-case, alias lookup; raises on unknown spelling (fails loudly).
  * `detect_utc_rows` / `normalise_timestamps` - a row is UTC if its text ends in `Z`; asserts this equals `source_system == legacy_pos`; IST = UTC + 5:30 only for those rows; keeps the original `created_at` text.
  * `timezone_evidence` - for orders logged in both systems, proves the legacy clock is exactly 330 minutes behind (1,547 of 1,547 pairs).
  * `duplicate_diagnostics`, `remove_duplicates` - proves `order_id` is the right key (0 conflicts) then keeps one row (prefers the app row).
  * `flag_test_orders`, `link_refunds` - refund `O123-R` -> original `O123`; refund amount = `-gmv`; checks every link exists and refund <= original.
  * `clean_orders` - runs the steps in order and writes one log row per issue (affected / corrected / removed / remaining).
* **Dataset:** orders.csv (+ stores/riders/customers for relationship checks). **Output:** `outputs/cleaned_data/*`, `reports/data_quality_report.csv`. **Questions:** Q1, Q10, Q11.

## src/feature_engineering.py
* Adds `hour`, `is_night`, `since_launch`, `week_no`, `hour_band`; joins refunds back to the original order (`refund_gmv`, `net_gmv`); computes `goods_margin`, `net_revenue`, `rider_cost`, `packaging_cost`, `on_time`; adds `night_enabled` and `experiment_group`.
* **Why separate from cleaning:** cleaning fixes errors; features are business logic. **Questions:** Q2-Q9, Q12.

## src/business_metrics.py
* **What:** the contribution-margin model and the 12 answers in pandas.
* **Key code:** `build_store_night_grid` (every night-enabled store x every night - including zero-order ones), `allocate_store_cost` (cost / n orders), `cm_table` (any grouping; adds idle store cost), `reconcile_costs` (ties back to the cost sheet), `breakeven_table` (orders per store-night needed = 2,300 / variable CM per order), `compute_pandas_answers`.
* **Questions:** Q6, Q7 (and Q2-Q5, Q8, Q9, Q12 in `compute_pandas_answers`).

## src/experiment_analysis.py
* `build_user_table` - one row per assigned user (zeros kept). `randomisation_checks` - sizes, duplicates, city balance, standardised mean differences, compliance. `proportion_test`, `continuous_test`, `poisson_rate_ratio`, `clustered_aov` - the right test per outcome. `weekly_novelty` - weekly lift + Poisson panel with customer-clustered SE. `adjusted_effects` - robustness.
* **Question:** Q12 and "should free delivery continue?".

## src/validation.py and src/sql_runner.py
* SQL (`sql/00_clean_views.sql`) re-cleans the raw CSVs independently in DuckDB; `validation.compare_answers` checks every metric of the 12 answers against pandas; `compare_unit_econ` checks CM tables and experiment totals; `integrity_checks` asserts properties of the cleaned data.

## src/answers.py, src/eda_charts.py, src/dashboard_export.py, src/report_generator.py, src/pipeline.py
* `answers.py` builds `answers_to_12_questions.csv` (result, definition, SQL, pandas check, explanation, interpretation - all from computed values). `eda_charts.py` draws 19 PNGs. `dashboard_export.py` writes the Power BI tables and `expected_kpis.csv`. `report_generator.py` writes both PDFs from real results. `pipeline.py` is the shared "clean -> features -> CM -> users" function used by `run_project.py` and the notebooks.

## SQL files
* `00_clean_views.sql` independent cleaning views; `01_data_quality.sql` 13 diagnostic queries on raw data; `02_business_questions.sql` Q1-Q12; `03_unit_economics.sql` waterfall, city, hour, store, week, reconciliation; `04_experiment_analysis.sql` group sizes, balance, outcomes per assigned user, AOV, weekly, compliance.

## Notebooks
| Notebook | What it shows | Questions |
|----------|---------------|-----------|
| 01 data understanding | every file, columns, keys, timestamp formats, cost sheet, questions.md vs brief | - |
| 02 data quality & cleaning | evidence for UTC, duplicates, refunds, tests; cleaning log; integrity checks | Q1, Q10, Q11 |
| 03 EDA | all 19 charts with commentary | context |
| 04 business questions | pandas answers, SQL answers, comparison, answer table | Q1-Q12 |
| 05 unit economics | CM waterfall, by city/hour/store/week, zero-order store-night demo, reconciliation, break-even | Q6, Q7 |
| 06 experiment | randomisation, tests, adjusted model, novelty | Q12 |

## Tests
`tests/test_data_cleaning.py` (city, UTC conversion incl. midnight crossing, duplicates, repeats kept, refund link, test/cancel removal, real counts), `test_business_metrics.py` (night/launch boundaries, formulas, zero-order store-night, reconciliation, real answers), `test_experiment_analysis.py` (denominators, tests vs SciPy, undefined % lift), `test_validation.py` (SQL = pandas, integrity, mismatch detector).
