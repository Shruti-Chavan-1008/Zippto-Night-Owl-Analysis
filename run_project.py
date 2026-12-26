"""One command to reproduce everything:  python run_project.py   (add --skip-notebooks / --skip-tests to go faster)

Order: clean -> features & unit economics -> SQL (independent) -> validation -> experiment -> charts -> dashboard data
       -> answers csv -> PDFs -> (optional) execute notebooks -> (optional) pytest
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src import answers as AN                      # noqa: E402
from src import business_metrics as BM             # noqa: E402
from src import config as C                        # noqa: E402
from src import dashboard_export as DB             # noqa: E402
from src import eda_charts as CH                   # noqa: E402
from src import experiment_analysis as EA          # noqa: E402
from src import pipeline as P                      # noqa: E402
from src import report_generator as RG             # noqa: E402
from src import sql_runner as S                    # noqa: E402
from src import validation as V                    # noqa: E402


def step(msg):
    print(f"\n[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main(skip_notebooks=False, skip_tests=False):
    t0 = time.time()
    step("1/9 Cleaning raw data, building features and unit economics")
    ctx = P.build_context()
    P.save_cleaned(ctx)
    e = ctx.clean.extras
    print(f"  raw rows {e['n_raw_rows']:,} | duplicates removed {e['n_duplicate_rows_removed']:,} | UTC rows {e['n_utc_raw_rows']:,} | delivered orders {len(ctx.orders):,}")

    step("2/9 Running independent SQL (DuckDB on the raw CSVs)")
    sql = S.run_all(save=True)

    step("3/9 Validating pandas vs SQL, integrity checks, cost reconciliation")
    cmp_ = V.compare_answers(ctx.answers, sql)
    gt = EA.group_totals(ctx.users, ctx.orders)
    ue = V.compare_unit_econ(ctx.orders, ctx.grid, gt, sql)
    ic = V.integrity_checks(ctx.orders, ctx.clean.refunds, e, ctx.stores)
    rec = BM.reconcile_costs(ctx.orders, ctx.grid, ctx.cost_sheet, ctx.rider_cost)
    cmp_.to_csv(C.RESULTS_DIR / "validation_sql_vs_pandas_12_questions.csv", index=False)
    ue.to_csv(C.RESULTS_DIR / "validation_unit_economics_and_experiment.csv", index=False)
    ic.to_csv(C.RESULTS_DIR / "validation_integrity_checks.csv", index=False)
    rec.to_csv(C.RESULTS_DIR / "cost_reconciliation.csv", index=False)
    print(f"  12-question comparison: {int(cmp_.match.sum())}/{len(cmp_)} match | unit-econ/experiment: {int(ue.match.sum())}/{len(ue)} | integrity: {int(ic.passed.sum())}/{len(ic)} | cost reconciliation: {rec.reconciled.all()}")
    if not (cmp_.match.all() and ue.match.all() and ic.passed.all() and rec.reconciled.all()):
        raise SystemExit("VALIDATION FAILED - see outputs/analysis_results/validation_*.csv")

    step("4/9 Unit-economics tables")
    for by, name in [("period", "period"), ("city", "city"), (["city", "period"], "city_period"), ("hour_band", "hour_band"), ("hour", "hour"), ("store_id", "store"), ("week_no", "week")]:
        t = BM.cm_table(ctx.orders if name not in ("store",) else ctx.orders, ctx.grid, by, since_launch_only=(name != "week"))
        t.to_csv(C.RESULTS_DIR / f"unit_economics_by_{name}.csv", index=False)
    BM.cm_table(ctx.orders[ctx.orders["is_night"]], ctx.grid, "store_id").to_csv(C.RESULTS_DIR / "unit_economics_by_store.csv", index=False)
    BM.breakeven_table(ctx.orders, ctx.grid, "city").to_csv(C.RESULTS_DIR / "breakeven_by_city.csv", index=False)
    BM.breakeven_table(ctx.orders, ctx.grid, "store_id").to_csv(C.RESULTS_DIR / "breakeven_by_store.csv", index=False)

    step("5/9 Experiment analysis")
    nf = ctx.orders[ctx.orders["since_launch"] & ctx.orders["is_night"]]
    rand = EA.randomisation_checks(ctx.experiment, ctx.customers, ctx.users, nf)
    res = EA.experiment_results(ctx.users, ctx.orders)
    weekly, trend = EA.weekly_novelty(ctx.users, ctx.orders)
    adj = EA.adjusted_effects(ctx.users)
    for k, v in rand.items():
        v.to_csv(C.RESULTS_DIR / f"experiment_randomisation_{k}.csv", index=False)
    res.to_csv(C.RESULTS_DIR / "experiment_results.csv", index=False)
    weekly.to_csv(C.RESULTS_DIR / "experiment_weekly_novelty.csv", index=False)
    trend.to_csv(C.RESULTS_DIR / "experiment_novelty_trend_model.csv", index=False)
    adj.to_csv(C.RESULTS_DIR / "experiment_adjusted_effects.csv", index=False)
    gt.to_csv(C.RESULTS_DIR / "experiment_group_totals.csv", index=False)

    step("6/9 Charts")
    charts = CH.make_all_charts(ctx, res, weekly, gt)
    print(f"  {len(charts)} charts saved in outputs/charts/")

    step("7/9 Dashboard datasets and answers table")
    sizes = DB.export_dashboard_data(ctx, res, weekly)
    DB.expected_kpis(ctx, res).to_csv(C.DASHBOARD_DIR / "expected_kpis.csv", index=False)
    ans = AN.build_answers_table(ctx, sql, res, weekly)
    ans.to_csv(C.REPORTS_DIR / "answers_to_12_questions.csv", index=False, encoding="utf-8-sig")
    print(f"  dashboard tables: {len(sizes)} | answers: {len(ans)} rows, all SQL==pandas: {bool(ans.sql_matches_pandas.all())}")

    step("8/9 PDF reports")
    RG.build_final_report(ctx, ans, res, weekly, trend, adj, gt, rand, ue, rec, ic, cmp_)
    RG.build_cfo_memo(ctx, res, weekly, gt, rec, ue)
    from pypdf import PdfReader
    print("  final_report.pdf pages:", len(PdfReader(str(C.REPORTS_DIR / "final_report.pdf")).pages), "| cfo_memo.pdf pages:", len(PdfReader(str(C.REPORTS_DIR / "cfo_memo.pdf")).pages))

    if not skip_notebooks:
        step("9a Executing notebooks")
        for nb in sorted((ROOT / "notebooks").glob("*.ipynb")):
            subprocess.run([sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace",
                            "--ExecutePreprocessor.timeout=900", str(nb)], check=True, cwd=ROOT / "notebooks")
            print("  executed", nb.name)
    if not skip_tests:
        step("9b Running pytest")
        subprocess.run([sys.executable, "-m", "pytest", "-q"], check=True, cwd=ROOT)
    step(f"DONE in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-notebooks", action="store_true")
    ap.add_argument("--skip-tests", action="store_true")
    a = ap.parse_args()
    main(a.skip_notebooks, a.skip_tests)
