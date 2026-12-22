"""Free-delivery vs control experiment analysis.

What it does
------------
* Builds ONE ROW PER ASSIGNED USER (all 42,000, including users who never ordered - they stay in the denominator).
* Checks the randomisation: group sizes, duplicate / missing assignments, city balance, pre-experiment covariates
  (tenure, pre-launch orders, pre-launch GMV) via standardised mean differences and tests, and treatment compliance
  (free-delivery users must really pay Rs 0 delivery fee on night orders).
* Estimates the effect (intention-to-treat) on conversion, frequency, AOV, night orders per user and contribution
  margin per user with the right test for each outcome type:
      binary      -> two-proportion z-test, Newcombe CI, relative-risk CI, Cohen's h
      count       -> Poisson regression with robust SE (rate ratio) + Welch t-test + Mann-Whitney
      continuous  -> Welch t-test + bootstrap CI (users have heavy-tailed spend), Cohen's d
      AOV (order-level, repeated orders per customer) -> OLS with customer-clustered SE
* Weekly novelty analysis: weekly lift and a Poisson panel model with cluster-robust SE for the group x week trend.

Dataset used: cleaned delivered orders (with CM) + experiment_assignment.csv + customers.csv.
Business question: Q12 and the whole "should free delivery continue?" decision.
Caveat baked into the outputs: this is a randomised experiment, so the effect is causal for the TESTED policy over
the observed 8 weeks; it is not evidence about longer-run habit formation or other cities/times.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

from . import config as C

Z = 1.959963984540054  # 95%


# ----------------------------------------------------------------------------------------------
# User table
# ----------------------------------------------------------------------------------------------
def build_user_table(orders: pd.DataFrame, experiment: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
    """One row per assigned user with outcomes since launch (delivered orders) and pre-launch covariates."""
    post = orders[orders["since_launch"]]
    pre = orders[~orders["since_launch"]]
    night = post[post["is_night"]]
    day = post[~post["is_night"]]

    users = experiment[["customer_id", "experiment_group", "assigned_at"]].drop_duplicates("customer_id").merge(
        customers[["customer_id", "city", "signup_date"]], on="customer_id", how="left")
    users["tenure_days"] = (C.LAUNCH_TS - users["signup_date"]).dt.days

    def agg(df, prefix, with_cm=True):
        g = df.groupby("customer_id").agg(**{f"{prefix}orders": ("order_id", "size"), f"{prefix}gmv": ("gmv", "sum")})
        if with_cm:
            g[f"{prefix}cm"] = df.groupby("customer_id")["contribution_margin"].sum()
            g[f"{prefix}vcm"] = df.groupby("customer_id")["variable_cm"].sum()
        return g

    users = users.merge(agg(post, "", True), left_on="customer_id", right_index=True, how="left")
    users = users.merge(agg(night, "night_", True), left_on="customer_id", right_index=True, how="left")
    users = users.merge(agg(day, "day_", True), left_on="customer_id", right_index=True, how="left")
    pre_g = pre.groupby("customer_id").agg(pre_orders=("order_id", "size"), pre_gmv=("gmv", "sum"))
    users = users.merge(pre_g, left_on="customer_id", right_index=True, how="left")
    num = [c for c in users.columns if c.endswith(("orders", "gmv", "cm", "vcm"))]
    users[num] = users[num].fillna(0.0)            # assigned users with zero orders stay in the data as zeros
    users["converted"] = (users["orders"] > 0).astype(int)
    users["night_converted"] = (users["night_orders"] > 0).astype(int)
    users["is_free"] = (users["experiment_group"] == "free_delivery").astype(int)
    return users


# ----------------------------------------------------------------------------------------------
# Randomisation checks
# ----------------------------------------------------------------------------------------------
def smd(a: pd.Series, b: pd.Series) -> float:
    """Standardised mean difference (a - b) / pooled SD. |SMD| < 0.1 is conventionally 'balanced'."""
    sp = np.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2)
    return float((a.mean() - b.mean()) / sp) if sp > 0 else 0.0


def randomisation_checks(experiment: pd.DataFrame, customers: pd.DataFrame, users: pd.DataFrame,
                         night_orders_with_fee: pd.DataFrame) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    counts = experiment["experiment_group"].value_counts()
    n, k = int(counts.sum()), int(counts.get("free_delivery", 0))
    binom_p = stats.binomtest(k, n, 0.5).pvalue
    integrity = pd.DataFrame([
        ("Assigned users", n, ""),
        ("free_delivery users", k, f"{k / n:.2%}"),
        ("control users", int(counts.get("control", 0)), f"{counts.get('control', 0) / n:.2%}"),
        ("50/50 split test (binomial) p-value", round(float(binom_p), 4), "p > 0.05: consistent with a fair coin"),
        ("Duplicate assignments (customer_id repeated)", int(experiment["customer_id"].duplicated().sum()), "must be 0"),
        ("Customers in customers.csv with no assignment", int((~customers["customer_id"].isin(experiment["customer_id"])).sum()), "must be 0"),
        ("Assignments for unknown customers", int((~experiment["customer_id"].isin(customers["customer_id"])).sum()), "must be 0"),
        ("Missing group / assigned_at values", int(experiment[["experiment_group", "assigned_at"]].isna().sum().sum()), "must be 0"),
        ("Distinct assignment timestamps", int(experiment["assigned_at"].nunique()), "1 = everyone assigned on launch day"),
    ], columns=["check", "value", "comment"])
    out["integrity"] = integrity

    ct = pd.crosstab(users["city"], users["experiment_group"])
    chi2, p, dof, _ = stats.chi2_contingency(ct)
    city = ct.copy()
    city["free_share_pct"] = city["free_delivery"] / city.sum(axis=1) * 100
    city = city.reset_index()
    city["chi2_p_value_all_cities"] = round(float(p), 4)
    out["city_balance"] = city

    rows = []
    free, ctrl = users[users["is_free"] == 1], users[users["is_free"] == 0]
    for col, label in [("tenure_days", "Tenure at launch (days since signup)"),
                       ("pre_orders", "Delivered orders before launch (Aug 3 - Sep 27)"),
                       ("pre_gmv", "GMV before launch (Rs)")]:
        t = stats.ttest_ind(free[col], ctrl[col], equal_var=False)
        rows.append((label, ctrl[col].mean(), free[col].mean(), smd(free[col], ctrl[col]), float(t.pvalue)))
    cov = pd.DataFrame(rows, columns=["covariate", "control_mean", "free_delivery_mean", "std_mean_diff", "welch_p_value"])
    cov["balanced_abs_smd_lt_0.1"] = cov["std_mean_diff"].abs() < 0.1
    out["covariate_balance"] = cov

    nf = night_orders_with_fee
    comp = nf.groupby(["experiment_group", "delivery_fee"]).size().rename("night_orders").reset_index()
    out["compliance"] = comp
    return out


# ----------------------------------------------------------------------------------------------
# Test helpers
# ----------------------------------------------------------------------------------------------
def _wilson(x: int, n: int) -> tuple[float, float]:
    p = x / n
    d = 1 + Z**2 / n
    c = (p + Z**2 / (2 * n)) / d
    h = Z * np.sqrt(p * (1 - p) / n + Z**2 / (4 * n**2)) / d
    return c - h, c + h


def proportion_test(name: str, x1: int, n1: int, x0: int, n0: int) -> dict:
    """x1/n1 = free delivery, x0/n0 = control. Newcombe CI for risk difference; log-RR CI for relative lift."""
    p1, p0 = x1 / n1, x0 / n0
    l1, u1 = _wilson(x1, n1)
    l0, u0 = _wilson(x0, n0)
    diff = p1 - p0
    lo = diff - np.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)
    hi = diff + np.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)
    pp = (x1 + x0) / (n1 + n0)
    z = diff / np.sqrt(pp * (1 - pp) * (1 / n1 + 1 / n0))
    pval = 2 * (1 - stats.norm.cdf(abs(z)))
    se_log_rr = np.sqrt(1 / x1 - 1 / n1 + 1 / x0 - 1 / n0)
    rr = p1 / p0
    h = 2 * np.arcsin(np.sqrt(p1)) - 2 * np.arcsin(np.sqrt(p0))
    return dict(metric=name, outcome_type="binary", test="Two-proportion z-test (pooled); Newcombe-Wilson CI",
                control=p0, free_delivery=p1, abs_diff=diff, ci_low=lo, ci_high=hi,
                pct_lift=(rr - 1) * 100, pct_lift_ci_low=(rr * np.exp(-Z * se_log_rr) - 1) * 100,
                pct_lift_ci_high=(rr * np.exp(Z * se_log_rr) - 1) * 100, p_value=pval,
                effect_size_name="Cohen's h", effect_size=h, n_control=n0, n_free_delivery=n1)


def _bootstrap_diff(a: np.ndarray, b: np.ndarray, reps: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Bootstrap mean(a)-mean(b) and relative lift; resampling USERS (so repeated orders stay together)."""
    diffs, rels = np.empty(reps), np.empty(reps)
    for i in range(reps):
        ma = a[rng.integers(0, len(a), len(a))].mean()
        mb = b[rng.integers(0, len(b), len(b))].mean()
        diffs[i], rels[i] = ma - mb, (ma / mb - 1) * 100 if mb != 0 else np.nan
    return diffs, rels


def continuous_test(name: str, free: np.ndarray, ctrl: np.ndarray, outcome_type: str = "continuous",
                    seed: int = C.RANDOM_SEED, reps: int = C.BOOTSTRAP_REPS) -> dict:
    t = stats.ttest_ind(free, ctrl, equal_var=False)
    diff = free.mean() - ctrl.mean()
    se = np.sqrt(free.var(ddof=1) / len(free) + ctrl.var(ddof=1) / len(ctrl))
    sp = np.sqrt((free.var(ddof=1) + ctrl.var(ddof=1)) / 2)
    rng = np.random.default_rng(seed)
    bd, br = _bootstrap_diff(free, ctrl, reps, rng)
    mw = stats.mannwhitneyu(free, ctrl, alternative="two-sided").pvalue
    return dict(metric=name, outcome_type=outcome_type,
                test=f"Welch t-test; bootstrap CI ({reps} user resamples); Mann-Whitney p={mw:.3g}",
                control=ctrl.mean(), free_delivery=free.mean(), abs_diff=diff,
                ci_low=float(np.nanpercentile(bd, 2.5)), ci_high=float(np.nanpercentile(bd, 97.5)),
                pct_lift=(free.mean() / ctrl.mean() - 1) * 100 if ctrl.mean() > 0 else np.nan,
                pct_lift_ci_low=float(np.nanpercentile(br, 2.5)) if ctrl.mean() > 0 else np.nan,
                pct_lift_ci_high=float(np.nanpercentile(br, 97.5)) if ctrl.mean() > 0 else np.nan,
                p_value=float(t.pvalue), effect_size_name="Cohen's d", effect_size=diff / sp if sp else np.nan,
                n_control=len(ctrl), n_free_delivery=len(free), welch_ci_low=diff - Z * se, welch_ci_high=diff + Z * se,
                mann_whitney_p=float(mw),
                note="" if ctrl.mean() > 0 else "% lift not defined: control mean is not positive (use the absolute Rs difference)")


def poisson_rate_ratio(name: str, users: pd.DataFrame, col: str) -> dict:
    """Count outcome per assigned user: Poisson GLM, log link, robust (HC1) SE. exp(beta) = rate ratio."""
    X = sm.add_constant(users[["is_free"]].astype(float))
    res = sm.GLM(users[col].astype(float), X, family=sm.families.Poisson()).fit(cov_type="HC1")
    b, se = res.params["is_free"], res.bse["is_free"]
    rr = float(np.exp(b))
    ctrl = users.loc[users.is_free == 0, col]
    free = users.loc[users.is_free == 1, col]
    disp = float(users[col].var() / users[col].mean())
    return dict(metric=f"{name} (rate ratio)", outcome_type="count",
                test=f"Poisson GLM, robust SE (variance/mean = {disp:.2f}: robust SE guards against over-dispersion)",
                control=ctrl.mean(), free_delivery=free.mean(), abs_diff=free.mean() - ctrl.mean(),
                ci_low=np.nan, ci_high=np.nan, pct_lift=(rr - 1) * 100,
                pct_lift_ci_low=(np.exp(b - Z * se) - 1) * 100, pct_lift_ci_high=(np.exp(b + Z * se) - 1) * 100,
                p_value=float(res.pvalues["is_free"]), effect_size_name="Rate ratio", effect_size=rr,
                n_control=len(ctrl), n_free_delivery=len(free))


def clustered_aov(name: str, orders: pd.DataFrame, value: str = "gmv") -> dict:
    """Order-level mean (AOV) by group with SE clustered by customer (a customer's orders are not independent)."""
    d = orders[orders["experiment_group"].isin(["free_delivery", "control"])].copy()
    d["is_free"] = (d["experiment_group"] == "free_delivery").astype(float)
    X = sm.add_constant(d[["is_free"]])
    res = sm.OLS(d[value], X).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(d["customer_id"])[0]})
    b = res.params["is_free"]
    lo, hi = res.conf_int().loc["is_free"]
    ctrl_mean = res.params["const"]
    sp = d[value].std()
    nb = d.groupby("experiment_group")["customer_id"].nunique()
    return dict(metric=name, outcome_type="continuous (order-level, clustered)",
                test="OLS on order value, standard errors clustered by customer",
                control=ctrl_mean, free_delivery=ctrl_mean + b, abs_diff=b, ci_low=lo, ci_high=hi,
                pct_lift=b / ctrl_mean * 100, pct_lift_ci_low=lo / ctrl_mean * 100, pct_lift_ci_high=hi / ctrl_mean * 100,
                p_value=float(res.pvalues["is_free"]), effect_size_name="Cohen's d (order level)", effect_size=b / sp,
                n_control=int((d["is_free"] == 0).sum()), n_free_delivery=int((d["is_free"] == 1).sum()),
                note=f"n = orders; customers: control {nb.get('control', 0)}, free {nb.get('free_delivery', 0)}")


# ----------------------------------------------------------------------------------------------
# Main experiment table
# ----------------------------------------------------------------------------------------------
def experiment_results(users: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    f, c = users[users.is_free == 1], users[users.is_free == 0]
    post = orders[orders["since_launch"] & orders["experiment_group"].isin(["free_delivery", "control"])]
    rows = []
    rows.append(proportion_test("Conversion: users with >=1 delivered order since launch", int(f.converted.sum()), len(f), int(c.converted.sum()), len(c)))
    rows.append(proportion_test("Night conversion: users with >=1 night order", int(f.night_converted.sum()), len(f), int(c.night_converted.sum()), len(c)))
    rows.append(continuous_test("Orders per assigned user (all hours)", f["orders"].to_numpy(float), c["orders"].to_numpy(float), "count"))
    rows.append(poisson_rate_ratio("Orders per assigned user (all hours)", users, "orders"))
    rows.append(continuous_test("Night orders per assigned user", f["night_orders"].to_numpy(float), c["night_orders"].to_numpy(float), "count"))
    rows.append(poisson_rate_ratio("Night orders per assigned user", users, "night_orders"))
    rows.append(continuous_test("Day orders per assigned user", f["day_orders"].to_numpy(float), c["day_orders"].to_numpy(float), "count"))
    rows.append(clustered_aov("AOV - all orders (GMV, Rs)", post))
    rows.append(clustered_aov("AOV - night orders (GMV, Rs)", post[post["is_night"]]))
    rows.append(continuous_test("Contribution margin per assigned user - all orders (Rs)", f["cm"].to_numpy(float), c["cm"].to_numpy(float)))
    rows.append(continuous_test("Contribution margin per assigned user - night orders only (Rs)", f["night_cm"].to_numpy(float), c["night_cm"].to_numpy(float)))
    rows.append(continuous_test("Contribution margin per assigned user - day orders only (Rs)", f["day_cm"].to_numpy(float), c["day_cm"].to_numpy(float)))
    rows.append(continuous_test("Variable CM per assigned user (before fixed night store cost) - all orders (Rs)", f["vcm"].to_numpy(float), c["vcm"].to_numpy(float)))
    rows.append(continuous_test("Variable CM per assigned user (before fixed night store cost) - night orders (Rs)", f["night_vcm"].to_numpy(float), c["night_vcm"].to_numpy(float)))
    res = pd.DataFrame(rows)
    res["significant_at_5pct"] = res["p_value"] < 0.05
    return res


def group_totals(users: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    """Overall group contribution margin and per-order/per-user views (Rs)."""
    post = orders[orders["since_launch"] & orders["experiment_group"].isin(["free_delivery", "control"])]
    rows = []
    for g, ug in users.groupby("experiment_group"):
        og = post[post["experiment_group"] == g]
        ng = og[og["is_night"]]
        rows.append(dict(
            experiment_group=g, assigned_users=len(ug), users_with_order=int(ug.converted.sum()),
            delivered_orders=len(og), night_orders=len(ng), gmv=og["gmv"].sum(), net_revenue=og["net_revenue"].sum(),
            night_delivery_fee_revenue=ng["delivery_fee"].sum(), total_cm=og["contribution_margin"].sum(),
            night_cm=ng["contribution_margin"].sum(), total_variable_cm=og["variable_cm"].sum(),
            night_variable_cm=ng["variable_cm"].sum(), variable_cm_per_assigned_user=og["variable_cm"].sum() / len(ug),
            day_cm=og.loc[~og["is_night"], "contribution_margin"].sum(),
            cm_per_assigned_user=og["contribution_margin"].sum() / len(ug),
            night_cm_per_night_order=ng["contribution_margin"].mean(),
            night_orders_per_assigned_user=len(ng) / len(ug)))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
# Novelty (weekly) analysis
# ----------------------------------------------------------------------------------------------
def weekly_novelty(users: pd.DataFrame, orders: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    post = orders[orders["since_launch"] & orders["is_night"] & orders["experiment_group"].isin(["free_delivery", "control"])]
    weeks = sorted(orders.loc[orders["since_launch"], "week_no"].unique())
    base = users[["customer_id", "is_free", "experiment_group"]]
    cnt = post.groupby(["customer_id", "week_no"]).size().rename("n").reset_index()
    cm = post.groupby(["customer_id", "week_no"])["contribution_margin"].sum().rename("cm").reset_index()
    panel = base.merge(pd.DataFrame({"week_no": weeks}), how="cross")
    panel = panel.merge(cnt, on=["customer_id", "week_no"], how="left").merge(cm, on=["customer_id", "week_no"], how="left")
    panel[["n", "cm"]] = panel[["n", "cm"]].fillna(0.0)

    rows = []
    for w, d in panel.groupby("week_no"):
        f, c = d[d.is_free == 1], d[d.is_free == 0]
        t = stats.ttest_ind(f["n"], c["n"], equal_var=False)
        diff = f["n"].mean() - c["n"].mean()
        se = np.sqrt(f["n"].var(ddof=1) / len(f) + c["n"].var(ddof=1) / len(c))
        rows.append(dict(week_no=int(w), week_in_experiment=int(w - min(weeks) + 1),
                         control_night_orders_per_user=c["n"].mean(), free_night_orders_per_user=f["n"].mean(),
                         abs_diff=diff, pct_lift=(f["n"].mean() / c["n"].mean() - 1) * 100,
                         ci_low=diff - Z * se, ci_high=diff + Z * se, p_value=float(t.pvalue),
                         control_night_cm_per_user=c["cm"].mean(), free_night_cm_per_user=f["cm"].mean(),
                         night_cm_diff_per_user=f["cm"].mean() - c["cm"].mean(),
                         night_orders_control=int(c["n"].sum()), night_orders_free=int(f["n"].sum())))
    weekly = pd.DataFrame(rows)

    panel["t"] = panel["week_no"] - min(weeks)                 # 0 ... 7
    panel["is_free_f"] = panel["is_free"].astype(float)
    panel["free_x_t"] = panel["is_free_f"] * panel["t"]
    X = sm.add_constant(panel[["is_free_f", "t", "free_x_t"]])
    groups = pd.factorize(panel["customer_id"])[0]
    res = sm.GLM(panel["n"], X, family=sm.families.Poisson()).fit(cov_type="cluster", cov_kwds={"groups": groups})
    trend = pd.DataFrame({
        "term": ["free_delivery (rate ratio in week 1 of experiment)", "week trend, control (rate ratio per week)",
                 "free_delivery x week (change in lift per week; <1 = novelty fading)"],
        "rate_ratio": np.exp(res.params[["is_free_f", "t", "free_x_t"]].to_numpy()),
        "ci_low": np.exp(res.conf_int().loc[["is_free_f", "t", "free_x_t"]][0].to_numpy()),
        "ci_high": np.exp(res.conf_int().loc[["is_free_f", "t", "free_x_t"]][1].to_numpy()),
        "p_value": res.pvalues[["is_free_f", "t", "free_x_t"]].to_numpy()})
    first, last = weekly.iloc[:4], weekly.iloc[4:]
    def lift(d):
        return (d["night_orders_free"].sum() / d["night_orders_control"].sum()) * (users["is_free"].eq(0).sum() / users["is_free"].eq(1).sum()) - 1
    trend.attrs["first_half_lift_pct"] = float(lift(first) * 100)
    trend.attrs["second_half_lift_pct"] = float(lift(last) * 100)
    return weekly, trend


def adjusted_effects(users: pd.DataFrame) -> pd.DataFrame:
    """Robustness: re-estimate the main effects adjusting for city, tenure and pre-launch orders.

    Randomisation makes adjustment unnecessary for validity, but it should give the same answer (and tighter CIs).
    """
    d = users.copy()
    X = pd.get_dummies(d[["is_free", "tenure_days", "pre_orders", "city"]], columns=["city"], drop_first=True).astype(float)
    X = sm.add_constant(X)
    rows = []
    for col, label in [("night_orders", "Night orders per user (adjusted rate ratio)"), ("orders", "All orders per user (adjusted rate ratio)")]:
        r = sm.GLM(d[col].astype(float), X, family=sm.families.Poisson()).fit(cov_type="HC1")
        b, se = r.params["is_free"], r.bse["is_free"]
        rows.append(dict(metric=label, estimate=float(np.exp(b)), ci_low=float(np.exp(b - Z * se)), ci_high=float(np.exp(b + Z * se)),
                         p_value=float(r.pvalues["is_free"]), unit="rate ratio (1 = no effect)"))
    for col, label in [("cm", "CM per user, all orders (adjusted Rs difference)"), ("vcm", "Variable CM per user, all orders (adjusted Rs difference)"),
                       ("night_vcm", "Variable CM per user, night orders (adjusted Rs difference)")]:
        r = sm.OLS(d[col].astype(float), X).fit(cov_type="HC1")
        lo, hi = r.conf_int().loc["is_free"]
        rows.append(dict(metric=label, estimate=float(r.params["is_free"]), ci_low=float(lo), ci_high=float(hi),
                         p_value=float(r.pvalues["is_free"]), unit="Rs per assigned user"))
    return pd.DataFrame(rows)
