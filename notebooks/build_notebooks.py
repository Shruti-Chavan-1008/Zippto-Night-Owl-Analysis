"""Regenerates the six notebooks (without outputs). Run run_project.py or `jupyter nbconvert --execute` to fill outputs.
Usage: python notebooks/build_notebooks.py
"""
from pathlib import Path

import nbformat as nbf

HERE = Path(__file__).resolve().parent
SETUP = '''import sys
from pathlib import Path
ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
sys.path.insert(0, str(ROOT))
import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd, matplotlib.pyplot as plt, seaborn as sns
from IPython.display import Image, display
from src import config as C, data_loader as L, data_cleaning as DC, business_metrics as BM, experiment_analysis as EA, pipeline as P, sql_runner as S, validation as V
pd.set_option("display.width", 200); pd.set_option("display.max_columns", 40); pd.set_option("display.float_format", lambda v: f"{v:,.4f}")'''


def nb(cells, name):
    n = nbf.v4.new_notebook()
    n.cells = [nbf.v4.new_markdown_cell(c[1]) if c[0] == "md" else nbf.v4.new_code_cell(c[1]) for c in cells]
    n.metadata["kernelspec"] = {"display_name": "Python 3", "language": "python", "name": "python3"}
    nbf.write(n, HERE / name)


md = lambda t: ("md", t)
code = lambda t: ("code", t)

# ------------------------------------------------------------------------------------------------ 01
nb([md("""# 01 - Data understanding
**What this notebook does:** opens every file in the original Zippto dataset, checks columns, types, keys, formats and the cost sheet, and compares `questions.md` with the project brief.
**Why it exists:** you must understand the raw data before cleaning it - never assume the schema.
**Datasets used:** everything in `data/raw/` (read-only). **Output:** understanding only (no files written). **Questions addressed:** none directly - it prepares Q1-Q12."""),
     code(SETUP),
     md("## 1. Which files are in the dataset?"),
     code('''files = sorted(p.name for p in C.RAW_DIR.iterdir())
pd.DataFrame({"file": files, "size_kb": [round((C.RAW_DIR / f).stat().st_size / 1024, 1) for f in files]})'''),
     md("## 2. The documentation that ships with the data"),
     code('''print((C.RAW_DIR / "DATASET_README.md").read_text()); print("-" * 80); print((C.RAW_DIR / "questions.md").read_text())'''),
     md("""**questions.md vs the brief:** both define night as 00:00 <= IST < 04:00, launch as 28 Sep 2026 00:00 IST, and ask the same 12 questions (delivered orders, net GMV by city, night share, AOV, on-time, CM per order, worst city, repeat rate, refund rate, duplicates removed, UTC rows, night orders per assigned user). No conflict was found."""),
     md("## 3. orders.csv read as text (nothing reinterpreted)"),
     code('''raw = L.load_raw_orders()
print(raw.shape); display(raw.head(5)); display(raw.dtypes.to_frame("dtype (all text on purpose)").T)'''),
     code('''for c in ["status", "source_system", "is_test", "promised_minutes", "promo_code"]:
    display(raw[c].value_counts(dropna=False).rename(c).to_frame().T)
print("distinct city spellings:", raw.city.nunique()); print(raw.city.value_counts().to_dict())'''),
     md("## 4. Timestamp formats - two of them"),
     code('''pattern = raw.created_at.str.replace(r"\\d", "9", regex=True)
display(pd.crosstab(raw.source_system, pattern))
print("Examples:", raw.created_at.iloc[0], "|", raw[raw.source_system == "legacy_pos"].created_at.iloc[0])'''),
     md("`legacy_pos` rows end in `Z` (UTC); `app` rows have no suffix. Whether `app` is IST is *tested* in notebook 02."),
     md("## 5. Other tables and keys"),
     code('''customers, stores, riders, exp = L.load_customers(), L.load_stores(), L.load_riders(), L.load_experiment()
for name, d in [("customers", customers), ("stores", stores), ("riders", riders), ("experiment_assignment", exp)]:
    print(f"== {name}: {d.shape}"); display(d.head(3)); print(d.dtypes.to_dict())
print(stores.groupby("city").night_enabled.agg(["size", "sum"]).rename(columns={"size": "stores", "sum": "night_enabled"}))'''),
     code('''# key relationships
print("customers.customer_id unique:", customers.customer_id.is_unique, "| experiment.customer_id unique:", exp.customer_id.is_unique)
print("every customer assigned:", customers.customer_id.isin(exp.customer_id).all(), "| assignment timestamps:", exp.assigned_at.unique())
t = raw[~raw.customer_id.eq("C_TEST_QA")]
print("order customers missing from customers.csv:", (~t.customer_id.isin(customers.customer_id)).sum())
print("order stores missing from stores.csv:", (~raw.store_id.isin(stores.store_id)).sum(), "| riders missing:", (~raw.rider_id.isin(riders.rider_id)).sum())'''),
     md("## 6. The cost sheet"),
     code('''print(C.load_cost_sheet()); display(C.load_rider_cost_by_hour().to_frame().T)'''),
     md("""**Reading the cost sheet:** net revenue = 22% x (GMV - discount) + delivery fee; packaging Rs 7 per order; night store cost Rs 2,300 per night-enabled store per night; rider cost depends on the hour of the order (Rs 58 between 00:00 and 04:00).

**Understanding refunds and test orders (peek):**"""),
     code('''print(raw[raw.status == "REFUNDED"].head(3).to_string()); print(raw[raw.is_test == "True"].head(3).to_string())'''),
     ], "01_data_understanding.ipynb")

# ------------------------------------------------------------------------------------------------ 02
nb([md("""# 02 - Data quality and cleaning
**What it does:** demonstrates every data problem with evidence, runs the cleaning pipeline (`src/data_cleaning.py`) and prints the cleaning log.
**Why:** the 12 answers are only right if duplicates, UTC rows, test orders and refund rows are handled correctly.
**Datasets:** raw `orders.csv` + dimension tables. **Outputs:** cleaned files in `outputs/cleaned_data/`, `reports/data_quality_report.csv`.
**Questions:** Q1, Q10, Q11 directly; all others indirectly."""),
     code(SETUP), code("ctx = P.build_context(with_users=False); raw, clean = ctx.raw, ctx.clean; clean.extras['n_raw_rows']"),
     md("## 1. UTC vs IST - evidence, not assumption\nSome orders were logged by both systems. If `legacy_pos` is UTC its clock must be exactly 5h30m behind the app clock for every such pair."),
     code('''ev = clean.extras["timezone_evidence"]; ev'''),
     code('''display(Image(str(C.CHARTS_DIR / "19_timezone_evidence.png")))'''),
     md("**UTC rows (Q11):**"),
     code('''print("raw rows ending in Z:", raw.created_at.str.endswith("Z").sum(), "| legacy_pos rows:", (raw.source_system == "legacy_pos").sum())'''),
     md("## 2. Duplicates - which business key?\nWe test whether `order_id` is a valid key: after converting to IST, rows sharing an order_id must have identical content."),
     code('''diag = clean.extras["duplicate_diagnostics"]; diag'''),
     code('''d = raw[raw.order_id.duplicated(keep=False)].sort_values(["order_id", "source_system"]); d.head(8)'''),
     md("Result: **3,702** surplus rows (Q10). No duplicate group has conflicting content, and there are zero look-alike rows with different order_ids, so genuine repeat purchases are never touched."),
     md("## 3. Refunds"),
     code('''r = clean.refunds
print(len(r), "refund rows; all linked:", r.link_found.all())
display(r[["refund_fraction", "refund_lag_hours"]].describe())
print("refund is partial, not a full reversal; full reversals:", (r.refund_fraction > 0.9999).mean())'''),
     md("Refund rows are stamped **6 hours after** the original order. Reading their own timestamps would put refunds of evening orders in the 00:00-04:00 window:"),
     code('''naive_night = ((r.created_at_ist.dt.hour < 4)).sum(); pre = ((r.created_at_ist.dt.hour < 4) & (r.created_at_ist < C.LAUNCH_TS)).sum()
print(f"refund rows that LOOK like night rows: {naive_night:,}, of which before the night launch: {pre:,} (impossible -> proves refunds must inherit the original order's time)")'''),
     md("## 4. Test orders, statuses, missing values, relationships"),
     code('''print(len(clean.removed_tests), "test rows removed after de-dup;", clean.extras["n_test_rows_raw"], "in the raw file")
print(raw.status.value_counts().to_dict()); print(clean.extras["relationship_checks"])'''),
     md("## 5. The cleaning log (also saved as `reports/data_quality_report.csv`)"),
     code('''pd.set_option("display.max_colwidth", 90); clean.log'''),
     code('''P.save_cleaned(P.build_context()); sorted(p.name for p in C.CLEANED_DIR.iterdir())'''),
     md("## 6. Integrity checks on the cleaned data (all must be True)"),
     code('''V.integrity_checks(ctx.orders, clean.refunds, clean.extras, ctx.stores)'''),
     ], "02_data_quality_and_cleaning.ipynb")

# ------------------------------------------------------------------------------------------------ 03
nb([md("""# 03 - Exploratory data analysis
**What it does:** draws the 19 charts in `outputs/charts/` and shows the key ones with commentary.
**Datasets:** cleaned delivered orders (+ experiment results for the last charts). **Outputs:** PNGs.
**Questions:** context for Q2-Q9 and Q12."""),
     code(SETUP), code('''from src import eda_charts as CH
ctx = P.build_context(); res = EA.experiment_results(ctx.users, ctx.orders); weekly, trend = EA.weekly_novelty(ctx.users, ctx.orders); gt = EA.group_totals(ctx.users, ctx.orders)
charts = CH.make_all_charts(ctx, res, weekly, gt); len(charts)'''),
     code('''def show(n): display(Image(str(C.CHARTS_DIR / n), width=900))'''),
     md("## Demand: daily, weekly, city, hourly"), code('show("01_daily_orders.png"); show("02_weekly_orders.png")'),
     md("Day volume is flat (~2,570 a day); night adds ~520 a day from launch. Night is not cannibalising day demand."),
     code('show("03_city_orders.png"); show("04_hourly_demand.png")'),
     md("Night demand drops quickly from 00:00 to 04:00 - most of the night volume is in the first two hours."),
     md("## Night versus day, AOV, refunds, delivery"), code('show("05_night_vs_day.png"); show("06_aov.png"); show("07_refund_trend.png"); show("08_delivery_performance.png")'),
     md("Night orders are smaller, refunded more, and slower; the higher night on-time % comes from a looser 15-minute promise (the dashed line shows night within 10 minutes)."),
     md("## Contribution margin"), code('show("09_cm_waterfall.png"); show("10_cm_by_city_breakeven.png"); show("11_cm_by_hour.png"); show("12_cm_by_week.png"); show("13_cm_by_store.png")'),
     md("## Customer behaviour"), code('show("14_customer_repeat_behaviour.png")'),
     md("## Experiment"), code('show("15_experiment_results.png"); show("16_experiment_weekly_novelty.png"); show("17_experiment_margin.png")'),
     md("## Data quality"), code('show("18_data_quality_funnel.png")'),
     ], "03_exploratory_data_analysis.ipynb")

# ------------------------------------------------------------------------------------------------ 04
nb([md("""# 04 - The 12 business questions
**What it does:** answers all 12 questions in pandas, re-answers them in SQL (DuckDB, which re-cleans the raw CSVs itself) and compares both.
**Datasets:** cleaned orders (pandas) and raw CSVs (SQL). **Outputs:** `reports/answers_to_12_questions.csv`, `outputs/analysis_results/validation_sql_vs_pandas_12_questions.csv`.
**Questions:** Q1-Q12."""),
     code(SETUP), code('ctx = P.build_context(); A = ctx.answers'),
     md("## Pandas answers"),
     code('''for q, v in A.items(): print(q, {k: round(x, 4) for k, x in v["values"].items()})'''),
     md("## SQL answers (queries in `sql/02_business_questions.sql`)"),
     code('''sql = S.run_all(save=False)
for q in [f"Q{i}" for i in range(1, 13)]: print("\\n" + q); display(sql[q])'''),
     md("## Comparison - every metric must match"),
     code('''cmp_ = V.compare_answers(A, sql); print(cmp_.match.all(), len(cmp_)); cmp_'''),
     md("## The SQL behind each question"),
     code('''for q, t in S.question_sql_text().items(): print(f"--- {q}\\n{t}\\n")'''),
     md("## Final answer table (saved to reports/)"),
     code('''from src import answers as AN
res = EA.experiment_results(ctx.users, ctx.orders); weekly, _ = EA.weekly_novelty(ctx.users, ctx.orders)
tbl = AN.build_answers_table(ctx, sql, res, weekly)
tbl.to_csv(C.REPORTS_DIR / "answers_to_12_questions.csv", index=False, encoding="utf-8-sig")
pd.set_option("display.max_colwidth", 140); tbl[["question_no", "question", "actual_result", "sql_matches_pandas"]]'''),
     code('''for r in tbl.itertuples(): print(f"Q{r.question_no}: {r.explanation}\\n   -> {r.business_interpretation}\\n")'''),
     ], "04_business_questions.ipynb")

# ------------------------------------------------------------------------------------------------ 05
nb([md("""# 05 - Unit economics (contribution margin)
**What it does:** builds the CM model: net revenue, rider, packaging, night store cost (including store-nights with zero orders), by night/day, city, hour band, store and week; reconciles to the cost sheet; computes break-even volume.
**Datasets:** cleaned orders, stores.csv, cost_sheet.json, cost_rider_by_hour.csv. **Outputs:** `outputs/analysis_results/unit_economics_*.csv`.
**Questions:** Q6, Q7 and the CFO's night-profitability question."""),
     code(SETUP), code('ctx = P.build_context(with_users=False); o, grid = ctx.orders, ctx.grid'),
     md("""## Accounting definitions
* **net_revenue** = 0.22 x (gmv - discount) + delivery_fee (the cost sheet's definition; discounts reduce the goods base; the fee is added once)
* **CM** = net_revenue - rider_cost(hour) - packaging (Rs 7) - night store cost
* **Night store cost** = Rs 2,300 x (night-enabled stores) x (every night since launch). It is **fixed**: spread over each store-night's delivered orders; a store-night with zero orders keeps its cost as an *idle* line inside every total.
* **Refunds** are linked to the original order and reported as net GMV; they are not subtracted again inside net revenue (no double counting). A refund-adjusted CM is shown as a sensitivity."""),
     md("## Store-night grid - zero-order nights are in it"),
     code('''print(grid.shape, "store-nights; idle (zero-order) store-nights:", int(grid.is_idle.sum()), "| min orders in any store-night:", grid.n_orders.min())
grid.head()'''),
     md("This dataset has no zero-order store-night, but the model would charge one in full - proven below with a synthetic example (the unit test `test_cm_hand_calculation_with_store_cost_split` does the same)."),
     code('''from src import feature_engineering as FE
toy = pd.DataFrame({"order_id": ["a", "b"], "customer_id": ["C1", "C2"], "store_id": ["SBEN00", "SBEN00"], "city": "Bengaluru",
                    "created_at_ist": pd.to_datetime(["2026-09-28 01:00", "2026-09-28 02:00"]), "gmv": [1000, 1000], "discount": 0, "delivery_fee": [25, 0], "promised_minutes": 15, "delivered_minutes": 12})
t = FE.build_order_features(toy, pd.DataFrame({"original_order_id": [], "refund_gmv": []}), ctx.stores, ctx.experiment, ctx.cost_sheet, ctx.rider_cost)
tb, tg = BM.build_unit_economics_base(t, ctx.stores, ctx.cost_sheet)
print("store-nights:", len(tg), "| idle:", int(tg.is_idle.sum()), "| total store cost charged:", tg.store_cost.sum())
BM.cm_table(tb, tg, "period")[["period", "orders", "net_revenue", "store_cost_allocated", "idle_store_cost", "contribution_margin"]]'''),
     md("## Night vs day (Q6)"),
     code('''pd.set_option("display.float_format", lambda v: f"{v:,.2f}")
BM.cm_table(o, grid, "period").T'''),
     md("## By city, hour band, store and week"),
     code('''BM.cm_table(o, grid, ["city", "period"])[["city", "period", "orders", "net_revenue", "rider_cost", "packaging_cost", "store_cost_allocated", "contribution_margin", "cm_per_order"]]'''),
     code('''hb = BM.cm_table(o, grid, "hour_band"); hb[["hour_band", "orders", "net_revenue", "rider_cost", "store_cost_allocated", "contribution_margin", "cm_per_order"]]'''),
     code('''st = BM.cm_table(o[o.is_night], grid, "store_id"); st[["store_id", "orders", "contribution_margin", "cm_per_order"]].sort_values("cm_per_order")'''),
     code('''BM.cm_table(o, grid, "week_no", since_launch_only=False)[["week_no", "orders", "contribution_margin", "cm_per_order"]]'''),
     md("## Reconciliation to the original cost sheet"),
     code('''rec = BM.reconcile_costs(o, grid, ctx.cost_sheet, ctx.rider_cost); rec'''),
     md("## Break-even: why night loses money"),
     code('''BM.breakeven_table(o, grid, "city")[["city", "night_orders", "variable_cm_per_order", "orders_per_store_night", "breakeven_orders_per_store_night", "volume_multiple_needed", "cm_per_order"]]'''),
     md("Each night order earns about Rs 49 *before* the fixed store cost. A store needs ~47 orders a night to cover Rs 2,300; Bengaluru gets ~45, Mumbai ~40, Gurugram and Hyderabad ~23. **The problem is volume per store, not the price of an order.**"),
     code('''display(Image(str(C.CHARTS_DIR / "09_cm_waterfall.png"), width=900)); display(Image(str(C.CHARTS_DIR / "10_cm_by_city_breakeven.png"), width=900))'''),
     ], "05_unit_economics.ipynb")

# ------------------------------------------------------------------------------------------------ 06
nb([md("""# 06 - Experiment analysis (free delivery vs control)
**What it does:** checks the randomisation, estimates effects with appropriate tests and confidence intervals, and studies week-by-week novelty.
**Datasets:** experiment_assignment.csv, customers.csv, cleaned orders with CM. **Outputs:** `outputs/analysis_results/experiment_*.csv`.
**Questions:** Q12 and the free-delivery recommendation."""),
     code(SETUP), code('ctx = P.build_context(); u = ctx.users; o = ctx.orders'),
     md("## 1. Was the randomisation sound?"),
     code('''rand = EA.randomisation_checks(ctx.experiment, ctx.customers, u, o[o.since_launch & o.is_night])
for k, v in rand.items(): print("\\n" + k); display(v)'''),
     md("Group sizes are consistent with 50/50, no duplicate or missing assignment, cities balanced, pre-launch behaviour balanced. Tenure differs by ~3 days (SMD 0.03: immaterial) and the experiment complied: free group paid Rs 0, control Rs 25."),
     md("## 2. Effects (intention-to-treat; zero-order users stay in the denominator)"),
     code('''pd.set_option("display.max_colwidth", 70); res = EA.experiment_results(u, o)
res[["metric", "control", "free_delivery", "abs_diff", "ci_low", "ci_high", "pct_lift", "pct_lift_ci_low", "pct_lift_ci_high", "p_value", "effect_size_name", "effect_size"]]'''),
     md("""**Choosing the test by outcome type:** binary (conversion) -> two-proportion z-test; counts (orders per user) -> Welch / Poisson with robust SE (variance exceeds the mean, so robust SE is used); AOV -> order-level OLS with **customer-clustered** SE (a customer's orders are correlated); margin per user -> Welch + bootstrap (skewed)."""),
     code('''EA.group_totals(u, o).T'''),
     md("## 3. Robustness - adjust for city, tenure and pre-launch orders"),
     code('''EA.adjusted_effects(u)'''),
     md("## 4. Novelty effect"),
     code('''weekly, trend = EA.weekly_novelty(u, o); display(weekly[["week_no", "control_night_orders_per_user", "free_night_orders_per_user", "pct_lift", "p_value", "night_cm_diff_per_user"]]); display(trend); print(trend.attrs)'''),
     code('''display(Image(str(C.CHARTS_DIR / "16_experiment_weekly_novelty.png"), width=900))'''),
     md("""## 5. Conclusion (careful wording)
Free delivery **caused** more night orders per assigned user in this test (+14.9%, CI +10.1% to +19.7%), but the lift decays every week and margin per assigned user is lower (about -Rs 14, CI -Rs 20 to -Rs 8). Night conversion and AOV did not change significantly. The result is specific to the tested offer, cities and 8 weeks; it does not say what would happen with a smaller discount or a longer horizon."""),
     ], "06_experiment_analysis.ipynb")
print("notebooks written")
