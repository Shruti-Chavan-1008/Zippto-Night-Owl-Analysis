"""Central configuration: paths, business definitions and constants.

Why this file exists
--------------------
Every business definition (night hours, launch timestamp, city spellings...) lives in ONE place so the
notebooks, SQL runner, tests and reports can never disagree with each other.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]

RAW_DIR = PROJECT_ROOT / os.getenv("ZIPPTO_RAW_DIR", "data/raw")
INTERIM_DIR = PROJECT_ROOT / "data" / "interim"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
CLEANED_DIR = PROJECT_ROOT / "outputs" / "cleaned_data"
RESULTS_DIR = PROJECT_ROOT / "outputs" / "analysis_results"
CHARTS_DIR = PROJECT_ROOT / "outputs" / "charts"
REPORTS_DIR = PROJECT_ROOT / "reports"
SQL_DIR = PROJECT_ROOT / "sql"
DASHBOARD_DIR = PROJECT_ROOT / "dashboard" / "dashboard_data"

for _d in (INTERIM_DIR, PROCESSED_DIR, CLEANED_DIR, RESULTS_DIR, CHARTS_DIR, REPORTS_DIR, DASHBOARD_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ----------------------------------------------------------------------------------------------
# Business definitions (from questions.md / the problem statement)
# ----------------------------------------------------------------------------------------------
IST_OFFSET = pd.Timedelta(hours=5, minutes=30)          # IST = UTC + 05:30
LAUNCH_TS = pd.Timestamp("2026-09-28 00:00:00")          # night delivery launch, IST wall clock
NIGHT_START_HOUR = 0                                     # inclusive
NIGHT_END_HOUR = 4                                       # exclusive  -> night = 00:00 <= t < 04:00 IST
DATA_START_DATE = pd.Timestamp("2026-08-03")             # Monday, start of week 1 (from dataset README)
N_WEEKS = 16

VALID_STATUSES = {"DELIVERED", "REFUNDED", "CANCELLED"}
REFUND_SUFFIX = "-R"

# Raw city spellings found in orders.csv -> canonical city (rule: strip + lower-case + alias table).
CITY_ALIASES = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
}
CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]

# Time stamping: the 'source_system' column identifies the clock. legacy_pos writes ISO-8601 with a
# trailing 'Z' (UTC); app writes naive local IST. This is VERIFIED from the data in data_cleaning.timezone_evidence().
LEGACY_SOURCE = "legacy_pos"

RANDOM_SEED = int(os.getenv("ZIPPTO_RANDOM_SEED", "20261227"))
BOOTSTRAP_REPS = int(os.getenv("ZIPPTO_BOOTSTRAP_REPS", "2000"))

# Hour bands used by the dashboard and the unit-economics tables.
def hour_band(hour: int) -> str:
    if hour < 4:
        return f"Night {hour:02d}-{hour + 1:02d}"
    if hour < 6:
        return "Early 04-06"
    if hour < 12:
        return "Morning 06-12"
    if hour < 17:
        return "Afternoon 12-17"
    if hour < 22:
        return "Evening 17-22"
    return "Late 22-24"

HOUR_BAND_ORDER = [
    "Night 00-01", "Night 01-02", "Night 02-03", "Night 03-04", "Early 04-06",
    "Morning 06-12", "Afternoon 12-17", "Evening 17-22", "Late 22-24",
]


def load_cost_sheet() -> dict:
    """Costs exactly as provided (cost_sheet.json) - never hard-coded elsewhere."""
    with open(RAW_DIR / "cost_sheet.json", encoding="utf-8") as fh:
        return json.load(fh)


def load_rider_cost_by_hour() -> pd.Series:
    df = pd.read_csv(RAW_DIR / "cost_rider_by_hour.csv")
    return df.set_index("hour")["rider_cost_per_order"]
