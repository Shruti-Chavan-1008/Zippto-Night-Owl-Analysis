"""Business metrics and the contribution-margin (unit economics) model.

What it does
------------
1. Builds the store-night grid so night store cost is charged for EVERY night-enabled store on EVERY night since
   launch - including store-nights that received zero orders.
2. Allocates each store-night's cost to that store-night's delivered orders (cost / orders).  Idle store-nights
   (zero orders) cannot be spread over orders, so their cost is carried as an explicit 'idle' line - it is still
   included in every group total, in cost-per-order and in the reconciliation to the cost sheet.
3. Computes contribution margin (CM) by night/day, city, hour band, store and week.
4. Answers the 12 business questions in pandas (independent of the SQL answers - validation.py compares them).

Dataset used: order features from feature_engineering.py, stores.csv, cost_sheet.json, cost_rider_by_hour.csv.
Questions: Q1-Q9, Q12 (Q10/Q11 come from the cleaning log).

Accounting (documented in docs/ACCOUNTING_DEFINITIONS.md):
  CM = net_revenue - rider_cost - packaging_cost - allocated_store_cost  (- idle store cost at group level)
  net_revenue = 0.22 * (GMV - discount) + delivery_fee            (cost_sheet.json)
  Refunds are NOT in this headline CM (the cost sheet's definition has no refund term); the separate
  `refund_adjusted_*` columns reverse the 22% goods margin on refunded GMV as a sensitivity.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C

MONEY_COLS = ["gmv", "discount", "refund_gmv", "net_gmv", "delivery_fee", "goods_margin", "net_revenue",
              "rider_cost", "packaging_cost", "store_cost_allocated", "variable_cm"]


# ----------------------------------------------------------------------------------------------
# Night store cost (incl. store-nights with zero orders)
# ----------------------------------------------------------------------------------------------
def night_dates(orders: pd.DataFrame, launch_ts: pd.Timestamp = C.LAUNCH_TS) -> pd.DatetimeIndex:
    """Every night (identified by its IST calendar date) from launch date to the last date present in the data."""
    last = orders["order_date"].max()
    return pd.date_range(launch_ts.normalize(), last, freq="D")


def build_store_night_grid(orders: pd.DataFrame, stores: pd.DataFrame, cost_sheet: dict) -> pd.DataFrame:
    """One row per (night-enabled store x night since launch) with its order count and cost.

    Zero-order store-nights are kept (n_orders == 0, is_idle == True) because the store is open and paid for.
    """
    enabled = stores[stores["night_enabled"]][["store_id", "city"]]
    nights = pd.DataFrame({"night_date": night_dates(orders)})
    grid = enabled.merge(nights, how="cross")
    night_orders = orders[orders["is_night"] & orders["since_launch"] & orders["night_enabled"]]
    counts = night_orders.groupby(["store_id", "order_date"]).size().rename("n_orders").reset_index()
    counts = counts.rename(columns={"order_date": "night_date"})
    grid = grid.merge(counts, on=["store_id", "night_date"], how="left")
    grid["n_orders"] = grid["n_orders"].fillna(0).astype(int)
    grid["store_cost"] = float(cost_sheet["night_store_cost_per_store_per_night_inr"])
    grid["is_idle"] = grid["n_orders"] == 0
    grid["week_no"] = ((grid["night_date"] - C.DATA_START_DATE).dt.days // 7 + 1).astype(int)
    return grid


def allocate_store_cost(orders: pd.DataFrame, grid: pd.DataFrame) -> pd.DataFrame:
    """Give each night order at a night-enabled store its share (cost / orders) of that store-night's cost."""
    out = orders.copy()
    g = grid.rename(columns={"night_date": "order_date"})[["store_id", "order_date", "n_orders", "store_cost"]]
    out = out.merge(g, on=["store_id", "order_date"], how="left")
    applies = out["is_night"] & out["since_launch"] & out["night_enabled"] & out["n_orders"].notna() & (out["n_orders"] > 0)
    out["store_cost_allocated"] = np.where(applies, out["store_cost"] / out["n_orders"].replace(0, np.nan), 0.0)
    out["store_cost_allocated"] = out["store_cost_allocated"].fillna(0.0)
    out = out.drop(columns=["n_orders", "store_cost"])
    out["variable_cm"] = out["net_revenue"] - out["rider_cost"] - out["packaging_cost"]   # before the FIXED store cost
    out["contribution_margin"] = out["variable_cm"] - out["store_cost_allocated"]
    out["refund_adjusted_cm"] = out["contribution_margin"] - C_GM(out) * out["refund_gmv"]
    return out


def C_GM(df: pd.DataFrame) -> float:
    """Gross margin rate implied by the data (goods_margin / (gmv - discount)); equals the cost-sheet 22%."""
    base = (df["gmv"] - df["discount"]).sum()
    return float(df["goods_margin"].sum() / base) if base else 0.0


def build_unit_economics_base(orders: pd.DataFrame, stores: pd.DataFrame, cost_sheet: dict):
    grid = build_store_night_grid(orders, stores, cost_sheet)
    return allocate_store_cost(orders, grid), grid


# ----------------------------------------------------------------------------------------------
# Contribution margin tables
# ----------------------------------------------------------------------------------------------
GRID_KEYS = {"city": "city", "store_id": "store_id", "week_no": "week_no", "period": "period"}


def cm_table(orders: pd.DataFrame, grid: pd.DataFrame, by: list[str] | str, since_launch_only: bool = True) -> pd.DataFrame:
    """Aggregate the CM waterfall for any grouping. Idle store-night cost is added to matching groups.

    For groupings that cannot hold an idle store-night (e.g. hour band) an explicit
    'Idle store-nights (no orders)' row is appended so nothing is lost.
    """
    by = [by] if isinstance(by, str) else list(by)
    df = orders[orders["since_launch"]] if since_launch_only else orders
    agg = df.groupby(by, observed=True).agg(orders=("order_id", "size"), **{c: (c, "sum") for c in MONEY_COLS},
                                            refund_adjusted_cm=("refund_adjusted_cm", "sum"),
                                            on_time_pct=("on_time", "mean")).reset_index()
    agg["on_time_pct"] *= 100
    idle = grid[grid["is_idle"]].assign(period="Night").rename(columns={"store_cost": "idle_store_cost"})
    idle = idle[idle["night_date"] >= C.LAUNCH_TS.normalize()] if since_launch_only else idle
    keys_ok = all(k in GRID_KEYS for k in by)
    if keys_ok:
        idle_g = idle.groupby(by)["idle_store_cost"].sum().reset_index()
        agg = agg.merge(idle_g, on=by, how="outer").fillna({c: 0 for c in agg.columns if c not in by})
        agg["idle_store_cost"] = agg["idle_store_cost"].fillna(0.0)
    else:
        agg["idle_store_cost"] = 0.0
        if len(idle):
            row = {c: 0.0 for c in agg.columns}
            row.update({by[0]: "Idle store-nights (no orders)", "idle_store_cost": float(idle["idle_store_cost"].sum())})
            for k in by[1:]:
                row[k] = ""
            agg = pd.concat([agg, pd.DataFrame([row])], ignore_index=True)
    agg["total_cost"] = agg["rider_cost"] + agg["packaging_cost"] + agg["store_cost_allocated"] + agg["idle_store_cost"]
    agg["contribution_margin"] = agg["net_revenue"] - agg["total_cost"]
    agg["cm_per_order"] = np.where(agg["orders"] > 0, agg["contribution_margin"] / agg["orders"].replace(0, np.nan), np.nan)
    agg["refund_adjusted_cm"] = agg["refund_adjusted_cm"] - agg["idle_store_cost"]
    agg["refund_adjusted_cm_per_order"] = np.where(agg["orders"] > 0, agg["refund_adjusted_cm"] / agg["orders"].replace(0, np.nan), np.nan)
    return agg


def reconcile_costs(orders: pd.DataFrame, grid: pd.DataFrame, cost_sheet: dict, rider_cost_by_hour: pd.Series) -> pd.DataFrame:
    """Prove the allocated costs add back to the original cost sheet (the brief's reconciliation requirement)."""
    sl = orders[orders["since_launch"]]
    n_stores = int(grid["store_id"].nunique())
    n_nights = int(grid["night_date"].nunique())
    expected_store = n_stores * n_nights * cost_sheet["night_store_cost_per_store_per_night_inr"]
    allocated = float(sl["store_cost_allocated"].sum())
    idle = float(grid.loc[grid["is_idle"], "store_cost"].sum())
    expected_rider = float(sl["hour"].map(rider_cost_by_hour).sum())
    expected_pack = len(sl) * cost_sheet["packaging_cost_per_order"]
    rows = [
        ("Night store cost: stores x nights x Rs per store-night", expected_store, allocated + idle,
         "allocated to orders + idle store-nights"),
        ("Rider cost: sum of cost_rider_by_hour over delivered orders", expected_rider, float(sl["rider_cost"].sum()), ""),
        ("Packaging: delivered orders x Rs per order", expected_pack, float(sl["packaging_cost"].sum()), ""),
        ("Net revenue = 22% x (GMV - discount) + delivery fee",
         cost_sheet["gross_margin_on_goods"] * float((sl["gmv"] - sl["discount"]).sum()) + float(sl["delivery_fee"].sum()),
         float(sl["net_revenue"].sum()), ""),
    ]
    rec = pd.DataFrame(rows, columns=["component", "cost_sheet_expected", "model_total", "note"])
    rec["difference"] = rec["model_total"] - rec["cost_sheet_expected"]
    rec["reconciled"] = rec["difference"].abs() < 0.01
    return rec


# ----------------------------------------------------------------------------------------------
# The 12 questions in pandas
# ----------------------------------------------------------------------------------------------
def compute_pandas_answers(orders: pd.DataFrame, grid: pd.DataFrame, experiment: pd.DataFrame, extras: dict) -> dict:
    """Return {Qn: {'values': {...}, 'detail': ...}} computed with pandas only."""
    sl = orders[orders["since_launch"]]
    night, day = sl[sl["is_night"]], sl[~sl["is_night"]]
    ans: dict = {}

    ans["Q1"] = {"values": {"delivered_orders": float(len(orders))}}

    netg = sl.groupby("city")["net_gmv"].sum().sort_values(ascending=False)
    vals = {f"net_gmv|{c}": float(v) for c, v in netg.items()}
    vals.update({f"rank|{c}": float(i + 1) for i, c in enumerate(netg.index)})
    ans["Q2"] = {"values": vals, "detail": netg}

    ans["Q3"] = {"values": {"night_orders": float(len(night)), "total_orders": float(len(sl)),
                            "night_share_pct": float(len(night) / len(sl) * 100)}}
    ans["Q4"] = {"values": {"night_aov": float(night["gmv"].mean()), "day_aov": float(day["gmv"].mean())}}
    ans["Q5"] = {"values": {"night_on_time_pct": float(night["on_time"].mean() * 100),
                            "day_on_time_pct": float(day["on_time"].mean() * 100)}}

    cm = cm_table(orders, grid, "period")
    cmi = cm.set_index("period")
    q6 = {"night_cm_per_order": float(cmi.loc["Night", "cm_per_order"]), "day_cm_per_order": float(cmi.loc["Day", "cm_per_order"]),
          "night_cm_total": float(cmi.loc["Night", "contribution_margin"]), "day_cm_total": float(cmi.loc["Day", "contribution_margin"])}
    ans["Q6"] = {"values": q6, "detail": cm}

    cm_city = cm_table(orders, grid, ["city", "period"])
    nc = cm_city[cm_city["period"] == "Night"].set_index("city")["cm_per_order"].sort_values()
    q7 = {f"night_cm_per_order|{c}": float(v) for c, v in nc.items()}
    ans["Q7"] = {"values": q7, "detail": nc, "worst_city": nc.index[0]}

    per_cust = night.groupby("customer_id").size()
    ans["Q8"] = {"values": {"night_customers": float(len(per_cust)), "repeaters_2plus": float((per_cust >= 2).sum()),
                            "night_repeat_rate_pct": float((per_cust >= 2).mean() * 100)}}

    def refund_rate(d):
        return float(d["refund_gmv"].sum() / d["gmv"].sum() * 100)
    ans["Q9"] = {"values": {"night_refund_rate_pct": refund_rate(night), "day_refund_rate_pct": refund_rate(day),
                            "night_refunded_order_share_pct": float(night["is_refunded"].mean() * 100),
                            "day_refunded_order_share_pct": float(day["is_refunded"].mean() * 100)}}

    ans["Q10"] = {"values": {"duplicate_rows_removed": float(extras["n_duplicate_rows_removed"])}}
    ans["Q11"] = {"values": {"raw_rows_utc": float(extras["n_utc_raw_rows"])}}

    users = experiment.groupby("experiment_group").size()
    nc_g = night.groupby("experiment_group").size()
    free_rate = nc_g.get("free_delivery", 0) / users["free_delivery"]
    ctrl_rate = nc_g.get("control", 0) / users["control"]
    ans["Q12"] = {"values": {"free_delivery_night_orders_per_user": float(free_rate),
                             "control_night_orders_per_user": float(ctrl_rate),
                             "lift_pct": float((free_rate / ctrl_rate - 1) * 100),
                             "free_delivery_users": float(users["free_delivery"]), "control_users": float(users["control"]),
                             "free_delivery_night_orders": float(nc_g.get("free_delivery", 0)),
                             "control_night_orders": float(nc_g.get("control", 0))}}
    return ans


# ----------------------------------------------------------------------------------------------
# Break-even view: night store cost is FIXED per store-night, so volume matters
# ----------------------------------------------------------------------------------------------
def breakeven_table(orders: pd.DataFrame, grid: pd.DataFrame, by: str = "city") -> pd.DataFrame:
    """Orders per store-night needed to cover the Rs fixed cost, versus what each store actually achieves.

    variable CM per night order = net revenue - rider - packaging (before store cost).
    break-even orders per store-night = fixed cost per store-night / variable CM per order.
    """
    night = orders[orders["since_launch"] & orders["is_night"]]
    key = by
    v = night.groupby(key).agg(night_orders=("order_id", "size"), variable_cm=("variable_cm", "sum")).reset_index()
    g = grid.groupby(key).agg(store_nights=("store_id", "size"), store_cost=("store_cost", "sum"),
                              idle_store_nights=("is_idle", "sum")).reset_index()
    t = v.merge(g, on=key, how="outer").fillna(0)
    t["variable_cm_per_order"] = t["variable_cm"] / t["night_orders"].replace(0, np.nan)
    t["orders_per_store_night"] = t["night_orders"] / t["store_nights"]
    t["fixed_cost_per_store_night"] = t["store_cost"] / t["store_nights"]
    t["breakeven_orders_per_store_night"] = t["fixed_cost_per_store_night"] / t["variable_cm_per_order"]
    t["volume_multiple_needed"] = t["breakeven_orders_per_store_night"] / t["orders_per_store_night"]
    t["contribution_margin"] = t["variable_cm"] - t["store_cost"]
    t["cm_per_order"] = t["contribution_margin"] / t["night_orders"].replace(0, np.nan)
    return t
