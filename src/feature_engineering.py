"""Derive analysis columns from the cleaned delivered orders.

What it does: adds IST hour, night/day flag, launch flag, week number, hour band, per-order revenue, rider and
packaging cost, on-time flag, refund amounts (linked back from the refund rows) and experiment group.
Dataset used: cleaned delivered orders + refunds + stores + experiment_assignment + cost files.
Business questions: feeds Q2-Q9 and Q12 and every unit-economics table.

Accounting definitions (all from cost_sheet.json):
  goods_margin   = gross_margin_on_goods * (gmv - discount)         # 22% of GMV after discount
  net_revenue    = goods_margin + delivery_fee                        # the cost sheet's own definition
  rider_cost     = cost_rider_by_hour[hour of order in IST]
  packaging_cost = packaging_cost_per_order
Refunds are kept in their own columns (refund_gmv, net_gmv) so they are never double-counted inside net_revenue.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C


def add_time_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    ist = out["created_at_ist"]
    out["order_date"] = ist.dt.normalize()
    out["hour"] = ist.dt.hour
    out["is_night"] = (out["hour"] >= C.NIGHT_START_HOUR) & (out["hour"] < C.NIGHT_END_HOUR)
    out["period"] = np.where(out["is_night"], "Night", "Day")
    out["since_launch"] = ist >= C.LAUNCH_TS
    out["week_no"] = ((out["order_date"] - C.DATA_START_DATE).dt.days // 7 + 1).astype(int)
    out["hour_band"] = out["hour"].map(C.hour_band)
    return out


def attach_refunds(df: pd.DataFrame, refunds: pd.DataFrame) -> pd.DataFrame:
    """Refund amount is joined on original_order_id so it inherits the ORIGINAL order's night/day, city and week."""
    out = df.copy()
    per_order = refunds.groupby("original_order_id")["refund_gmv"].sum()
    out["refund_gmv"] = out["order_id"].map(per_order).fillna(0.0)
    out["is_refunded"] = out["refund_gmv"] > 0
    out["net_gmv"] = out["gmv"] - out["refund_gmv"]
    return out


def add_unit_economics(df: pd.DataFrame, cost_sheet: dict, rider_cost_by_hour: pd.Series) -> pd.DataFrame:
    out = df.copy()
    gm = cost_sheet["gross_margin_on_goods"]
    out["goods_margin"] = gm * (out["gmv"] - out["discount"])
    out["net_revenue"] = out["goods_margin"] + out["delivery_fee"]
    out["rider_cost"] = out["hour"].map(rider_cost_by_hour).astype(float)
    out["packaging_cost"] = float(cost_sheet["packaging_cost_per_order"])
    out["on_time"] = out["delivered_minutes"] <= out["promised_minutes"]
    return out


def add_dimensions(df: pd.DataFrame, stores: pd.DataFrame, experiment: pd.DataFrame) -> pd.DataFrame:
    out = df.merge(stores[["store_id", "night_enabled"]], on="store_id", how="left")
    out = out.merge(experiment[["customer_id", "experiment_group"]], on="customer_id", how="left")
    out["experiment_group"] = out["experiment_group"].fillna("not_in_experiment")
    return out


def build_order_features(delivered: pd.DataFrame, refunds: pd.DataFrame, stores: pd.DataFrame,
                         experiment: pd.DataFrame, cost_sheet: dict, rider_cost_by_hour: pd.Series) -> pd.DataFrame:
    df = add_time_features(delivered)
    df = attach_refunds(df, refunds)
    df = add_unit_economics(df, cost_sheet, rider_cost_by_hour)
    df = add_dimensions(df, stores, experiment)
    return df
