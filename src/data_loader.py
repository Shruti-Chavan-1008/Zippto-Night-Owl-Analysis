"""Load the ORIGINAL dataset without changing it.

Why: the brief says raw data must be preserved. Every column of orders.csv is read as TEXT first so that
no value is silently reinterpreted (e.g. '' vs NaN, timestamp strings). Cleaning happens in data_cleaning.py
and never writes back to data/raw/.
"""
from __future__ import annotations

import pandas as pd

from . import config as C


def load_raw_orders() -> pd.DataFrame:
    """orders.csv with every column as string (exact raw text preserved)."""
    return pd.read_csv(C.RAW_DIR / "orders.csv", dtype=str, keep_default_na=False)


def load_customers() -> pd.DataFrame:
    return pd.read_csv(C.RAW_DIR / "customers.csv", parse_dates=["signup_date"])


def load_stores() -> pd.DataFrame:
    df = pd.read_csv(C.RAW_DIR / "stores.csv")
    df["night_enabled"] = df["night_enabled"].astype(str).str.lower().eq("true")
    return df


def load_riders() -> pd.DataFrame:
    return pd.read_csv(C.RAW_DIR / "riders.csv")


def load_experiment() -> pd.DataFrame:
    return pd.read_csv(C.RAW_DIR / "experiment_assignment.csv", parse_dates=["assigned_at"])


def load_cleaned_orders() -> pd.DataFrame:
    """Cleaned DELIVERED orders produced by run_cleaning (outputs/cleaned_data)."""
    return pd.read_csv(
        C.CLEANED_DIR / "cleaned_delivered_orders.csv",
        parse_dates=["created_at_ist", "created_at_utc"],
    )
