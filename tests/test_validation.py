"""Independent SQL-vs-pandas validation and integrity checks on the real data."""
import pandas as pd

from src import experiment_analysis as EA
from src import validation as V


def test_all_twelve_answers_match_sql(ctx, sql_results):
    cmp = V.compare_answers(ctx.answers, sql_results)
    assert len(cmp) >= 40 and cmp["match"].all(), cmp[~cmp["match"]]


def test_unit_economics_and_experiment_match_sql(ctx, sql_results):
    gt = EA.group_totals(ctx.users, ctx.orders)
    ue = V.compare_unit_econ(ctx.orders, ctx.grid, gt, sql_results)
    assert ue["match"].all(), ue[~ue["match"]]


def test_integrity_checks_pass(ctx):
    ic = V.integrity_checks(ctx.orders, ctx.clean.refunds, ctx.clean.extras, ctx.stores)
    assert ic["passed"].all(), ic[~ic["passed"]]


def test_compare_answers_detects_a_mismatch():
    py = {f"Q{i}": {"values": {"x": 1.0}} for i in range(1, 13)}
    sq = {f"Q{i}": pd.DataFrame({"x": [1.0]}) for i in range(1, 13)}
    py["Q2"] = {"values": {"net_gmv|A": 1.0, "rank|A": 1.0}}
    sq["Q2"] = pd.DataFrame({"city": ["A"], "net_gmv": [1.0], "rank": [1]})
    py["Q7"] = {"values": {"night_cm_per_order|A": 1.0}}
    sq["Q7"] = pd.DataFrame({"city": ["A"], "night_cm_per_order": [1.0]})
    sq["Q5"] = pd.DataFrame({"x": [2.0]})
    cmp = V.compare_answers(py, sq)
    assert (~cmp["match"]).sum() == 1 and cmp.loc[~cmp["match"], "question"].iloc[0] == "Q5"


def test_sql_data_quality_numbers_agree_with_cleaning_log(ctx, sql_results):
    assert int(sql_results["DQ04_duplicate_order_ids"]["rows_to_remove"].iloc[0]) == ctx.clean.extras["n_duplicate_rows_removed"]
    assert int(sql_results["DQ08_refund_rows_and_links"]["refund_rows_after_dedupe"].iloc[0]) == len(ctx.clean.refunds)
    assert int(sql_results["DQ06_duplicate_groups_with_conflicting_content"]["conflicting_groups"].iloc[0]) == 0
