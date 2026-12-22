"""Independent validation: SQL (DuckDB, re-cleaned from raw) versus pandas, plus data-integrity assertions.

What it does
------------
1. `integrity_checks`   - assertions on the cleaned data (unique ids, no test/refund rows, IST range, night rule...).
2. `sql_to_values`      - turns each SQL answer into the same {metric: value} dictionary pandas produces.
3. `compare_answers`    - side-by-side comparison of all 12 answers (pandas vs SQL) with a tolerance.
4. `compare_unit_econ`  - extra cross-checks of contribution margin by city / store / hour / week and experiment totals.

Why it exists: the brief demands independent Python AND SQL validation. The SQL never imports the pandas cleaning
code - it re-derives everything from the raw csv files - so agreement is meaningful evidence.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C

TOL = 1e-6


# ----------------------------------------------------------------------------------------------
def sql_to_values(q: str, df: pd.DataFrame) -> dict[str, float]:
    """Convert a SQL answer table to the same key convention used by business_metrics.compute_pandas_answers."""
    if q == "Q2":
        vals = {f"net_gmv|{r.city}": float(r.net_gmv) for r in df.itertuples()}
        vals.update({f"rank|{r.city}": float(r.rank) for r in df.itertuples()})
        return vals
    if q == "Q7":
        return {f"night_cm_per_order|{r.city}": float(r.night_cm_per_order) for r in df.itertuples()}
    row = df.iloc[0]
    return {c: float(row[c]) for c in df.columns}


def compare_answers(py_answers: dict, sql_results: dict[str, pd.DataFrame], tol: float = TOL) -> pd.DataFrame:
    rows = []
    for q in [f"Q{i}" for i in range(1, 13)]:
        py = py_answers[q]["values"]
        sq = sql_to_values(q, sql_results[q])
        for k in py:
            a, b = py[k], sq.get(k, np.nan)
            ok = bool(np.isfinite(b) and abs(a - b) <= max(tol, tol * abs(a)))
            rows.append(dict(question=q, metric=k, pandas_value=a, sql_value=b, abs_difference=abs(a - b) if np.isfinite(b) else np.nan, match=ok))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
def compare_unit_econ(orders_cm: pd.DataFrame, grid: pd.DataFrame, users_by_group: pd.DataFrame, sql: dict[str, pd.DataFrame],
                      tol: float = 1e-6) -> pd.DataFrame:
    """Cross-check pandas unit-economics and experiment numbers against SQL (UE01-UE06, EX03)."""
    from .business_metrics import cm_table
    rows = []

    def add(name, a, b):
        rows.append(dict(check=name, pandas_value=float(a), sql_value=float(b), abs_difference=abs(float(a) - float(b)),
                         match=bool(abs(float(a) - float(b)) <= max(tol, tol * abs(float(a))))))

    city = cm_table(orders_cm, grid, ["city", "period"]).set_index(["city", "period"])["contribution_margin"]
    for r in sql["UE02_cm_by_city_night_vs_day"].itertuples():
        add(f"CM {r.city} {r.period}", city.loc[(r.city, r.period)], r.contribution_margin)

    hour = orders_cm[orders_cm["since_launch"]].groupby("hour")["contribution_margin"].sum()
    for r in sql["UE03_cm_by_hour"].itertuples():
        add(f"CM hour {r.hour}", hour.loc[r.hour], r.contribution_margin)

    wk = orders_cm.groupby("week_no")["contribution_margin"].sum()
    for r in sql["UE05_cm_by_week_all_weeks"].itertuples():
        add(f"CM week {r.week_no}", wk.loc[r.week_no], r.contribution_margin)

    st = cm_table(orders_cm[orders_cm["is_night"]], grid, "store_id").set_index("store_id")["contribution_margin"]
    for r in sql["UE04_night_cm_by_store"].itertuples():
        add(f"Night CM store {r.store_id}", st.loc[r.store_id], r.contribution_margin)

    rec = sql["UE06_cost_reconciliation_night_store_cost"].iloc[0]
    add("Night store cost: cost sheet vs allocated+idle (SQL)", rec["cost_sheet_total"], rec["allocated_plus_idle"])
    add("Night store cost: pandas allocated+idle vs SQL cost sheet total",
        orders_cm.loc[orders_cm["since_launch"], "store_cost_allocated"].sum() + grid.loc[grid["is_idle"], "store_cost"].sum(), rec["cost_sheet_total"])

    ex = sql["EX03_outcomes_per_assigned_user"].set_index("experiment_group")
    for g, r in users_by_group.set_index("experiment_group").iterrows():
        add(f"{g} CM per assigned user", r["cm_per_assigned_user"], ex.loc[g, "cm_per_user"])
        add(f"{g} night orders per assigned user", r["night_orders_per_assigned_user"], ex.loc[g, "night_orders_per_user"])
        add(f"{g} total group CM", r["total_cm"], ex.loc[g, "group_cm"])
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
def integrity_checks(orders: pd.DataFrame, refunds: pd.DataFrame, extras: dict, stores: pd.DataFrame) -> pd.DataFrame:
    """Hard assertions about the cleaned data. Every row of the output must have passed == True."""
    checks = []

    def chk(name, passed, detail=""):
        checks.append(dict(check=name, passed=bool(passed), detail=str(detail)))

    chk("order_id unique in cleaned delivered orders", orders["order_id"].is_unique)
    chk("no test orders remain", not (orders["customer_id"].str.contains("TEST").any() or orders["order_id"].str.startswith("T").any()))
    chk("only DELIVERED status", (orders["status"] == "DELIVERED").all())
    chk("no negative GMV rows (refunds are separate)", (orders["gmv"] > 0).all())
    chk("no refund ids ('-R') among delivered orders", not orders["order_id"].str.endswith("-R").any())
    chk("every refund links to a delivered original", refunds["link_found"].all(), f"unlinked={int((~refunds['link_found']).sum())}")
    chk("refund never exceeds original GMV", (refunds["refund_gmv"] <= refunds["original_gmv"] + 1e-6).all())
    chk("one refund per original order", refunds["original_order_id"].is_unique)
    chk("cities standardised to 4 values", set(orders["city"].unique()) == set(C.CITIES), sorted(orders["city"].unique()))
    chk("IST timestamps span 2026-08-03 .. 2026-11-22",
        orders["created_at_ist"].min().date().isoformat() == "2026-08-03" and orders["created_at_ist"].max().date().isoformat() == "2026-11-22",
        f"{orders['created_at_ist'].min()} -> {orders['created_at_ist'].max()}")
    chk("all 16 weeks present", sorted(orders["week_no"].unique()) == list(range(1, 17)))
    chk("night flag == IST hour in [0,4)", (orders["is_night"] == orders["created_at_ist"].dt.hour.lt(4)).all())
    chk("no delivered NIGHT orders before launch", not (orders["is_night"] & ~orders["since_launch"]).any(),
        "all pre-launch 00:00-04:00 rows in the raw file are 6h-shifted refund rows, not orders")
    chk("night orders only at night-enabled stores", orders.loc[orders["is_night"], "night_enabled"].all())
    chk("delivered_minutes present on every delivered order", orders["delivered_minutes"].notna().all())
    chk("rows removed as duplicates == number of duplicated order_ids (exactly one surplus row per group)",
        extras["n_duplicate_rows_removed"] == extras["duplicate_diagnostics"]["duplicate_order_ids"], extras["n_duplicate_rows_removed"])
    chk("duplicate groups never conflict in content (order_id is a valid business key)",
        extras["duplicate_diagnostics"]["groups_with_conflicting_content"] == 0)
    chk("net revenue identity: 22%*(gmv-disc)+fee", np.allclose(orders["net_revenue"], 0.22 * (orders["gmv"] - orders["discount"]) + orders["delivery_fee"]))
    return pd.DataFrame(checks)
