"""Experiment calculations: zero-order users stay in denominators, tests match SciPy/closed-form, CI contains estimate."""
import numpy as np
import pandas as pd
import pytest
from scipy import stats

from src import experiment_analysis as EA


def test_zero_order_users_stay_in_denominator():
    orders = pd.DataFrame({"customer_id": ["C1", "C1", "C2"], "order_id": ["a", "b", "c"], "gmv": [100, 100, 100], "since_launch": True,
                           "is_night": [True, True, False], "contribution_margin": [10.0, 10.0, 5.0], "variable_cm": [12.0, 12.0, 5.0]})
    exp = pd.DataFrame({"customer_id": ["C1", "C2", "C3", "C4"], "experiment_group": ["free_delivery", "control", "control", "free_delivery"],
                        "assigned_at": pd.Timestamp("2026-09-28")})
    cust = pd.DataFrame({"customer_id": ["C1", "C2", "C3", "C4"], "city": "Mumbai", "signup_date": pd.Timestamp("2026-01-01")})
    u = EA.build_user_table(orders, exp, cust)
    assert len(u) == 4 and u.set_index("customer_id").loc["C3", "orders"] == 0
    assert u.groupby("experiment_group")["night_orders"].mean().to_dict() == {"control": 0.0, "free_delivery": 1.0}   # 2 orders / 2 users


def test_proportion_test_matches_closed_form():
    r = EA.proportion_test("x", 120, 1000, 100, 1000)
    pp = 220 / 2000
    z = (0.12 - 0.10) / np.sqrt(pp * (1 - pp) * 2 / 1000)
    assert r["abs_diff"] == pytest.approx(0.02) and r["p_value"] == pytest.approx(2 * (1 - stats.norm.cdf(z)))
    assert r["pct_lift"] == pytest.approx(20.0) and r["ci_low"] < 0.02 < r["ci_high"]


def test_continuous_test_matches_scipy_and_ci_contains_estimate():
    rng = np.random.default_rng(1)
    a, b = rng.poisson(0.75, 3000).astype(float), rng.poisson(0.65, 3000).astype(float)
    r = EA.continuous_test("y", a, b, reps=300)
    assert r["p_value"] == pytest.approx(stats.ttest_ind(a, b, equal_var=False).pvalue)
    assert r["ci_low"] < r["abs_diff"] < r["ci_high"]
    assert r["pct_lift"] == pytest.approx((a.mean() / b.mean() - 1) * 100)


def test_pct_lift_undefined_when_control_not_positive():
    r = EA.continuous_test("cm", np.array([-3.0, -2, -4, -5]), np.array([-1.0, -2, 0, -1]), reps=50)
    assert np.isnan(r["pct_lift"])


def test_smd_zero_for_identical_groups():
    s = pd.Series([1.0, 2, 3, 4])
    assert EA.smd(s, s) == 0.0


def test_real_experiment_headlines(ctx):
    q = ctx.answers["Q12"]["values"]
    assert q["free_delivery_users"] + q["control_users"] == 42000
    res = EA.experiment_results(ctx.users, ctx.orders).set_index("metric")
    row = res.loc["Night orders per assigned user"]
    assert row["pct_lift"] == pytest.approx(q["lift_pct"]) and row["p_value"] < 0.001
    assert row["pct_lift_ci_low"] < row["pct_lift"] < row["pct_lift_ci_high"]
    cm = res.loc["Contribution margin per assigned user - all orders (Rs)"]
    assert cm["abs_diff"] < 0 and cm["ci_high"] < 0
