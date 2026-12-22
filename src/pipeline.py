"""Pipeline stages shared by run_project.py and the notebooks (so every entry point uses identical logic)."""
from __future__ import annotations

import json
from dataclasses import dataclass

import pandas as pd

from . import business_metrics as BM
from . import config as C
from . import data_cleaning as DC
from . import data_loader as L
from . import experiment_analysis as EA
from . import feature_engineering as FE


@dataclass
class Context:
    raw: pd.DataFrame
    clean: DC.CleaningResult
    stores: pd.DataFrame
    customers: pd.DataFrame
    riders: pd.DataFrame
    experiment: pd.DataFrame
    cost_sheet: dict
    rider_cost: pd.Series
    orders: pd.DataFrame          # delivered orders with features + CM columns
    grid: pd.DataFrame            # store-night grid
    users: pd.DataFrame           # one row per assigned user
    answers: dict                 # pandas answers


def build_context(with_users: bool = True) -> Context:
    """Run cleaning -> features -> unit economics -> user table. Takes roughly 15 seconds."""
    raw = L.load_raw_orders()
    stores, customers, riders, experiment = L.load_stores(), L.load_customers(), L.load_riders(), L.load_experiment()
    clean = DC.clean_orders(raw, stores, riders, customers)
    cost_sheet, rider_cost = C.load_cost_sheet(), C.load_rider_cost_by_hour()
    feats = FE.build_order_features(clean.delivered, clean.refunds, stores, experiment, cost_sheet, rider_cost)
    orders, grid = BM.build_unit_economics_base(feats, stores, cost_sheet)
    users = EA.build_user_table(orders, experiment, customers) if with_users else pd.DataFrame()
    answers = BM.compute_pandas_answers(orders, grid, experiment, clean.extras)
    return Context(raw, clean, stores, customers, riders, experiment, cost_sheet, rider_cost, orders, grid, users, answers)


def save_cleaned(ctx: Context) -> None:
    """Write cleaned datasets (never touches data/raw)."""
    r = ctx.clean
    keep = ["order_id", "customer_id", "store_id", "rider_id", "city", "city_raw", "created_at", "source_system", "tz_stamped",
            "created_at_utc", "created_at_ist", "status", "gmv", "discount", "delivery_fee", "promo_code", "promised_minutes", "delivered_minutes"]
    r.delivered[keep].to_csv(C.CLEANED_DIR / "cleaned_delivered_orders.csv", index=False)
    r.refunds[keep + ["original_order_id", "refund_gmv", "original_gmv", "refund_fraction", "refund_lag_hours", "original_created_at_ist"]].to_csv(
        C.CLEANED_DIR / "cleaned_refunds_linked.csv", index=False)
    r.cancelled[keep].to_csv(C.CLEANED_DIR / "cleaned_cancelled_orders.csv", index=False)
    r.removed_duplicates.to_csv(C.INTERIM_DIR / "removed_duplicate_rows.csv", index=False)
    r.removed_tests.to_csv(C.INTERIM_DIR / "removed_test_orders.csv", index=False)
    r.log.to_csv(C.REPORTS_DIR / "data_quality_report.csv", index=False)
    with open(C.RESULTS_DIR / "data_quality_extras.json", "w", encoding="utf-8") as fh:
        json.dump(r.extras, fh, indent=2, default=str)
    # (the fully enriched order table is exported, slimmed, to dashboard/dashboard_data/fact_orders.csv)
    ctx.grid.to_csv(C.PROCESSED_DIR / "store_night_cost_grid.csv", index=False)
    ctx.users.to_csv(C.PROCESSED_DIR / "experiment_user_table.csv", index=False)
