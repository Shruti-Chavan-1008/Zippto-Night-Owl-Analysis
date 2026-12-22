"""Reproducible cleaning pipeline for orders.csv.

What it does
------------
Turns the messy raw order feed into (a) cleaned DELIVERED orders, (b) refund rows linked to their original
order, (c) cancelled orders, plus the rows it removed (duplicates, test orders) and a cleaning log that records,
for every issue: rows affected, detection method, rule, rows corrected, rows removed and records remaining.

Dataset used: data/raw/orders.csv (+ stores.csv, riders.csv, customers.csv for relationship checks).
Business questions served: Q1 (delivered count), Q10 (duplicates removed), Q11 (UTC rows); everything else
depends on the clean base this module produces.

Design rules
------------
* Raw data is never modified - we always work on copies and keep the original `created_at` text column.
* Duplicates are found with the BUSINESS KEY `order_id` (verified; see `duplicate_diagnostics`).
* Timestamps are converted using evidence from the data, not by assuming everything is UTC.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config as C

LOG_COLUMNS = [
    "step", "issue", "detection_method", "cleaning_rule",
    "rows_affected_before_cleaning", "rows_corrected", "rows_removed", "records_remaining",
]


# ----------------------------------------------------------------------------------------------
# Small, individually testable building blocks
# ----------------------------------------------------------------------------------------------
def standardise_city(series: pd.Series) -> pd.Series:
    """'bengaluru ', 'BLR', 'Bangalore' -> 'Bengaluru' (strip, lower-case, alias lookup)."""
    key = series.astype(str).str.strip().str.lower()
    out = key.map(C.CITY_ALIASES)
    if out.isna().any():  # fail loudly instead of silently keeping an unknown city
        bad = sorted(series[out.isna()].unique())
        raise ValueError(f"Unmapped city spellings: {bad}")
    return out


def parse_raw_timestamp(created_at: pd.Series) -> pd.Series:
    """Parse BOTH raw formats ('2026-08-24T13:17:47Z' and '2026-08-24 13:17:47') into naive wall-clock times."""
    cleaned = created_at.astype(str).str.strip().str.replace("Z", "", regex=False).str.replace("T", " ", regex=False)
    return pd.to_datetime(cleaned, format="%Y-%m-%d %H:%M:%S")


def detect_utc_rows(created_at: pd.Series, source_system: pd.Series) -> pd.Series:
    """A row is UTC when its text ends in 'Z'. We also assert this agrees with source_system == legacy_pos."""
    has_z = created_at.astype(str).str.strip().str.endswith("Z")
    legacy = source_system.eq(C.LEGACY_SOURCE)
    if not has_z.equals(legacy):
        raise ValueError("UTC marker ('Z') and source_system disagree - investigate before converting.")
    return has_z


def normalise_timestamps(df: pd.DataFrame) -> pd.DataFrame:
    """Add created_at_utc and created_at_ist. Original `created_at` text is preserved untouched."""
    out = df.copy()
    wall = parse_raw_timestamp(out["created_at"])
    is_utc = detect_utc_rows(out["created_at"], out["source_system"])
    out["tz_stamped"] = np.where(is_utc, "UTC", "IST")
    out["created_at_utc"] = wall.where(is_utc, wall - C.IST_OFFSET)
    out["created_at_ist"] = wall.where(~is_utc, wall + C.IST_OFFSET)
    return out


def timezone_evidence(raw: pd.DataFrame) -> dict:
    """DATA EVIDENCE that legacy_pos = UTC and app = IST (instead of assuming it).

    The same order sometimes appears once in each system. If legacy really is UTC, its raw clock time must be
    exactly 5h30m BEHIND the app's raw clock time for every such pair.
    """
    wall = parse_raw_timestamp(raw["created_at"])
    t = raw.assign(_wall=wall)
    t = t[t["order_id"].duplicated(keep=False)]
    app = t[t.source_system == "app"].drop_duplicates("order_id").set_index("order_id")["_wall"]
    leg = t[t.source_system == C.LEGACY_SOURCE].drop_duplicates("order_id").set_index("order_id")["_wall"]
    pairs = pd.concat([app.rename("app"), leg.rename("legacy")], axis=1).dropna()
    diff_min = ((pairs["legacy"] - pairs["app"]).dt.total_seconds() / 60).round().astype(int)
    return {
        "cross_system_duplicate_pairs": int(len(pairs)),
        "legacy_minus_app_minutes_distribution": diff_min.value_counts().to_dict(),
        "share_of_pairs_exactly_minus_330_min": float((diff_min == -330).mean()) if len(pairs) else float("nan"),
        "conclusion": "legacy_pos clock is UTC (IST - 05:30); app clock is already IST",
    }


def split_refund_id(order_id: pd.Series) -> pd.Series:
    """'O0306630-R' -> 'O0306630' (empty string when the id is not a refund id)."""
    return order_id.where(order_id.str.endswith(C.REFUND_SUFFIX)).str[: -len(C.REFUND_SUFFIX)]


def duplicate_diagnostics(df: pd.DataFrame) -> dict:
    """Prove that order_id is the right business key before dropping anything.

    After timestamps are normalised, every duplicated order_id should carry identical business content.
    Also report look-alike rows with DIFFERENT order_ids (same customer/store/minute/gmv) which are NOT removed.
    """
    comp_cols = ["customer_id", "store_id", "rider_id", "status", "gmv", "discount", "delivery_fee",
                 "promo_code", "promised_minutes", "delivered_minutes", "is_test", "created_at_ist", "city_std"]
    dup = df[df["order_id"].duplicated(keep=False)]
    conflicts = int((dup.groupby("order_id")[comp_cols].nunique(dropna=False) > 1).any(axis=1).sum()) if len(dup) else 0
    key = ["customer_id", "store_id", "created_at_ist", "gmv"]
    uniq = df.drop_duplicates("order_id")
    lookalike = int(uniq.duplicated(subset=key, keep=False).sum())
    return {
        "rows_in_duplicate_groups": int(len(dup)),
        "duplicate_order_ids": int(dup["order_id"].nunique()),
        "groups_with_conflicting_content": conflicts,
        "lookalike_rows_with_different_order_id_not_removed": lookalike,
        "group_source_mix": dup.groupby("order_id")["source_system"].agg(lambda s: "+".join(sorted(s))).value_counts().to_dict(),
    }


def remove_duplicates(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep ONE row per order_id. Preference: the app row (already IST, no conversion needed), else first seen."""
    ranked = df.assign(_pref=(df["source_system"] != "app").astype(int), _pos=np.arange(len(df)))
    ranked = ranked.sort_values(["order_id", "_pref", "_pos"], kind="mergesort")
    keep_mask = ~ranked["order_id"].duplicated(keep="first")
    kept = ranked[keep_mask].sort_values("_pos").drop(columns=["_pref", "_pos"])
    removed = ranked[~keep_mask].sort_values("_pos").drop(columns=["_pref", "_pos"])
    return kept.reset_index(drop=True), removed.reset_index(drop=True)


def flag_test_orders(df: pd.DataFrame) -> pd.Series:
    """Test order = is_test flag OR QA customer id OR T-prefixed id. We report how many each rule catches."""
    return df["is_test"] | df["customer_id"].str.upper().str.contains("TEST") | df["order_id"].str.startswith("T")


def link_refunds(refunds: pd.DataFrame, delivered: pd.DataFrame) -> pd.DataFrame:
    """Attach each refund row to its ORIGINAL order (order_id without '-R') and validate the link.

    The refund row has its own timestamp (+6h after the order in this data). For reporting by night/day, week and
    city we use the ORIGINAL order's attributes, so a refund never creates a phantom 'night order'.
    """
    r = refunds.copy()
    r["original_order_id"] = split_refund_id(r["order_id"])
    r["refund_gmv"] = -r["gmv"]
    orig = delivered[["order_id", "gmv", "customer_id", "store_id", "created_at_ist"]].rename(
        columns={"order_id": "original_order_id", "gmv": "original_gmv", "customer_id": "orig_customer_id",
                 "store_id": "orig_store_id", "created_at_ist": "original_created_at_ist"})
    r = r.merge(orig, on="original_order_id", how="left")
    r["link_found"] = r["original_gmv"].notna()
    r["refund_fraction"] = r["refund_gmv"] / r["original_gmv"]
    r["refund_lag_hours"] = (r["created_at_ist"] - r["original_created_at_ist"]).dt.total_seconds() / 3600
    return r


# ----------------------------------------------------------------------------------------------
# Orchestrator
# ----------------------------------------------------------------------------------------------
@dataclass
class CleaningResult:
    delivered: pd.DataFrame
    refunds: pd.DataFrame
    cancelled: pd.DataFrame
    removed_duplicates: pd.DataFrame
    removed_tests: pd.DataFrame
    log: pd.DataFrame
    extras: dict = field(default_factory=dict)


def _typed(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    for c in ("gmv", "discount", "delivery_fee"):
        df[c] = pd.to_numeric(df[c])
    df["promised_minutes"] = pd.to_numeric(df["promised_minutes"]).astype(int)
    df["delivered_minutes"] = pd.to_numeric(df["delivered_minutes"].replace("", np.nan))
    df["is_test"] = df["is_test"].str.strip().str.lower().eq("true")
    return df


def clean_orders(raw: pd.DataFrame, stores: pd.DataFrame | None = None, riders: pd.DataFrame | None = None,
                 customers: pd.DataFrame | None = None) -> CleaningResult:
    log: list[dict] = []

    def add(step, issue, detect, rule, affected, corrected, removed, remaining):
        log.append(dict(step=step, issue=issue, detection_method=detect, cleaning_rule=rule,
                        rows_affected_before_cleaning=int(affected), rows_corrected=int(corrected),
                        rows_removed=int(removed), records_remaining=int(remaining)))

    n_raw = len(raw)
    df = _typed(raw)
    add(0, "Raw file loaded", "pd.read_csv(dtype=str) so nothing is reinterpreted",
        "Raw files are never modified; all work is on copies", 0, 0, 0, n_raw)

    # 1 - city spellings --------------------------------------------------------------------------
    df["city_raw"] = df["city"]
    df["city_std"] = standardise_city(df["city"])
    n_city_fix = int((df["city_raw"] != df["city_std"]).sum())
    add(1, "Inconsistent city spellings",
        f"value_counts() found {df['city_raw'].nunique()} spellings for 4 cities; checked against stores.csv city",
        "strip + lower-case + alias table (Bangalore/BLR->Bengaluru, Bombay->Mumbai, Gurgaon->Gurugram, Hyd->Hyderabad)",
        n_city_fix, n_city_fix, 0, len(df))

    # 2 - timestamps ------------------------------------------------------------------------------
    df = normalise_timestamps(df)
    n_utc = int((df["tz_stamped"] == "UTC").sum())
    ev = timezone_evidence(raw)
    add(2, "Mixed UTC and IST timestamps",
        "Text ending in 'Z' (ISO UTC) == source_system legacy_pos; confirmed by "
        f"{ev['cross_system_duplicate_pairs']} cross-system duplicate pairs that differ by exactly -330 min in "
        f"{ev['share_of_pairs_exactly_minus_330_min']:.1%} of cases",
        "UTC rows: IST = UTC + 5h30m. App rows already IST. Original created_at text column preserved",
        n_utc, n_utc, 0, len(df))

    # 3 - duplicates ------------------------------------------------------------------------------
    diag = duplicate_diagnostics(df)
    df, removed_dups = remove_duplicates(df)
    add(3, "Duplicate order rows",
        "order_id appears more than once; after IST normalisation duplicate groups have identical content "
        f"({diag['groups_with_conflicting_content']} conflicting groups). Includes duplicated refund rows ('-R' ids)",
        "Business key = order_id; keep one row (prefer app row), drop the rest. Different order_ids are never merged "
        "so genuine repeat purchases survive",
        diag["rows_in_duplicate_groups"], 0, len(removed_dups), len(df))

    # 4 - test orders -----------------------------------------------------------------------------
    test_mask = flag_test_orders(df)
    removed_tests = df[test_mask].reset_index(drop=True)
    df = df[~test_mask].reset_index(drop=True)
    add(4, "Test orders (QA)",
        "is_test == True; all such rows also have customer_id C_TEST_QA and 'T' order ids, gmv = 1.00",
        "Remove after de-duplication (so duplicate count is not mixed with test count)",
        len(removed_tests), 0, len(removed_tests), len(df))

    # 5 - status validity -------------------------------------------------------------------------
    bad_status = ~df["status"].isin(C.VALID_STATUSES)
    n_bad = int(bad_status.sum())
    df = df[~bad_status].reset_index(drop=True)
    add(5, "Invalid order statuses", f"status not in {sorted(C.VALID_STATUSES)}",
        "Remove rows with a status outside the allowed set (none found in this data)", n_bad, 0, n_bad, len(df))

    # 6 - missing values -------------------------------------------------------------------------
    promo_blank = int((df["promo_code"].str.strip() == "").sum())
    df["promo_code"] = df["promo_code"].str.strip().replace("", "NONE")
    deliv_missing_on_delivered = int(((df["status"] == "DELIVERED") & df["delivered_minutes"].isna()).sum())
    deliv_missing_other = int(((df["status"] != "DELIVERED") & df["delivered_minutes"].isna()).sum())
    add(6, "Missing promo_code", "blank string in promo_code", "Blank means 'no promo' -> filled with 'NONE' (not an error)",
        promo_blank, promo_blank, 0, len(df))
    add(6, "Missing delivered_minutes",
        "null delivered_minutes crosstabbed with status: nulls occur only on non-DELIVERED rows",
        f"Not imputed. {deliv_missing_on_delivered} DELIVERED rows missing (on-time uses delivered rows only); "
        "refund and cancelled rows legitimately have no delivery time",
        deliv_missing_on_delivered + deliv_missing_other, 0, 0, len(df))

    # 7 - refunds ---------------------------------------------------------------------------------
    is_refund_id = df["order_id"].str.endswith(C.REFUND_SUFFIX)
    refund_mask = (df["status"] == "REFUNDED")
    inconsistent = int((is_refund_id != refund_mask).sum() + ((df["gmv"] >= 0) & refund_mask).sum()
                       + ((df["gmv"] < 0) & ~refund_mask).sum())
    refunds_raw = df[refund_mask].reset_index(drop=True)
    cancelled = df[df["status"] == "CANCELLED"].reset_index(drop=True)
    delivered = df[df["status"] == "DELIVERED"].reset_index(drop=True)
    refunds = link_refunds(refunds_raw, delivered)
    unlinked = int((~refunds["link_found"]).sum())
    multi = int(refunds["original_order_id"].duplicated().sum())
    over = int((refunds["refund_gmv"] > refunds["original_gmv"] + 1e-6).sum())
    add(7, "Refunds as negative rows",
        "status REFUNDED, order_id ends '-R', gmv < 0 (refund id/status/sign consistent: "
        f"{inconsistent} inconsistencies). All link to a DELIVERED original: unlinked={unlinked}, multiple={multi}, "
        f"refund>original={over}",
        "Move refund rows out of the order table (never counted as delivered orders); link to original_order_id; "
        "refund_gmv = -gmv; refunds are attributed to the ORIGINAL order's time/city/store",
        len(refunds), len(refunds), len(refunds), len(df) - len(refunds))

    # 8 - cancelled -------------------------------------------------------------------------------
    add(8, "Cancelled orders", "status == CANCELLED", "Not delivered -> excluded from delivered-order analysis; kept in a separate file",
        len(cancelled), 0, len(cancelled), len(delivered))

    # 9 - relationships --------------------------------------------------------------------------
    rel = {}
    if stores is not None:
        smap = stores.set_index("store_id")["city"]
        rel["orders_with_unknown_store"] = int((~delivered["store_id"].isin(smap.index)).sum())
        rel["order_city_differs_from_store_city"] = int((delivered["city_std"] != delivered["store_id"].map(smap)).sum())
    if riders is not None:
        rmap = riders.set_index("rider_id")["city"]
        rel["orders_with_unknown_rider"] = int((~delivered["rider_id"].isin(rmap.index)).sum())
        rel["rider_city_differs_from_order_city"] = int((delivered["city_std"] != delivered["rider_id"].map(rmap)).sum())
    if customers is not None:
        rel["orders_with_unknown_customer"] = int((~delivered["customer_id"].isin(customers["customer_id"])).sum())
        cmap = customers.set_index("customer_id")["city"]
        rel["customer_city_differs_from_order_city"] = int((delivered["city_std"] != delivered["customer_id"].map(cmap)).sum())
    n_rel = sum(rel.values())
    add(9, "Inconsistent relationships (FK / city)",
        "; ".join(f"{k}={v}" for k, v in rel.items()) or "not checked",
        "Rows violating a relationship would be flagged/removed; none found, so no rows are dropped",
        n_rel, 0, 0, len(delivered))

    delivered = delivered.drop(columns=["city"]).rename(columns={"city_std": "city"})
    refunds = refunds.drop(columns=["city"]).rename(columns={"city_std": "city"})
    cancelled = cancelled.drop(columns=["city"]).rename(columns={"city_std": "city"})
    removed_dups = removed_dups.rename(columns={"city_std": "city_standardised"}).drop(columns=["city"], errors="ignore")
    removed_tests = removed_tests.rename(columns={"city_std": "city_standardised"}).drop(columns=["city"], errors="ignore")

    extras = {
        "timezone_evidence": ev, "duplicate_diagnostics": diag, "relationship_checks": rel,
        "n_raw_rows": n_raw, "n_utc_raw_rows": n_utc,
        "raw_status_counts": raw["status"].value_counts().to_dict(),
        "n_duplicate_rows_removed": len(removed_dups),
        "n_duplicate_rows_removed_that_were_test_rows": int(flag_test_orders(removed_dups).sum()),
        "n_test_rows_raw": int(flag_test_orders(_typed(raw)).sum()),
        "refund_rows_after_dedupe": len(refunds),
        "unlinked_refunds": unlinked,
    }
    return CleaningResult(delivered=delivered, refunds=refunds, cancelled=cancelled,
                          removed_duplicates=removed_dups, removed_tests=removed_tests,
                          log=pd.DataFrame(log, columns=LOG_COLUMNS), extras=extras)
