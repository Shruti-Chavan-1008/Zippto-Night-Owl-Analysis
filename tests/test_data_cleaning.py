"""Cleaning rules: duplicates, timestamps, cities, refunds, tests, statuses - on tiny hand-made data AND the real file."""
import pandas as pd
import pytest

from src import data_cleaning as DC

COLS = ["order_id", "customer_id", "store_id", "rider_id", "city", "created_at", "source_system", "status", "gmv", "discount",
        "delivery_fee", "promo_code", "promised_minutes", "delivered_minutes", "is_test"]


def mk(rows):
    return pd.DataFrame(rows, columns=COLS).astype(str)


def row(oid="O1", cust="C1", store="SBEN00", city="Bengaluru", ts="2026-10-01 01:00:00", src="app", status="DELIVERED",
        gmv="500.0", disc="0.0", fee="15.0", promo="", prom="10", dm="9.0", test="False"):
    return [oid, cust, store, "RBEN000", city, ts, src, status, gmv, disc, fee, promo, prom, dm, test]


# ---- city standardisation ------------------------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [("bengaluru ", "Bengaluru"), ("BLR", "Bengaluru"), ("Bangalore", "Bengaluru"), ("Bombay", "Mumbai"),
                                          ("mumbai", "Mumbai"), ("Gurgaon", "Gurugram"), ("gurugram", "Gurugram"), ("Hyd", "Hyderabad"),
                                          ("hyderabad ", "Hyderabad")])
def test_city_standardisation(raw, expected):
    assert DC.standardise_city(pd.Series([raw])).iloc[0] == expected


def test_unknown_city_fails_loudly():
    with pytest.raises(ValueError):
        DC.standardise_city(pd.Series(["Pune"]))


# ---- timestamps ---------------------------------------------------------------------------------
def test_utc_converted_to_ist_and_app_untouched():
    df = mk([row("A", ts="2026-10-01T01:00:00Z", src="legacy_pos"), row("B", ts="2026-10-01 01:00:00", src="app")])
    out = DC.normalise_timestamps(df).set_index("order_id")
    assert out.loc["A", "created_at_ist"] == pd.Timestamp("2026-10-01 06:30:00")      # +5:30
    assert out.loc["B", "created_at_ist"] == pd.Timestamp("2026-10-01 01:00:00")      # already IST
    assert out.loc["B", "created_at_utc"] == pd.Timestamp("2026-09-30 19:30:00")
    assert out.loc["A", "created_at"] == "2026-10-01T01:00:00Z"                       # original text preserved


def test_utc_conversion_crosses_midnight_into_night():
    df = mk([row("A", ts="2026-09-27T18:30:00Z", src="legacy_pos")])                  # 00:00 IST on launch day
    out = DC.normalise_timestamps(df)
    assert out["created_at_ist"].iloc[0] == pd.Timestamp("2026-09-28 00:00:00")


def test_marker_and_source_disagreement_is_rejected():
    df = mk([row("A", ts="2026-10-01T01:00:00Z", src="app")])
    with pytest.raises(ValueError):
        DC.normalise_timestamps(df)


def test_cross_system_pair_converges_after_normalisation():
    df = mk([row("A", ts="2026-10-01 07:09:24", src="app"), row("A", ts="2026-10-01T01:39:24Z", src="legacy_pos")])
    out = DC.normalise_timestamps(df)
    assert out["created_at_ist"].nunique() == 1
    assert DC.timezone_evidence(df)["share_of_pairs_exactly_minus_330_min"] == 1.0


# ---- duplicates -----------------------------------------------------------------------------------
def test_duplicate_removed_and_app_row_preferred():
    df = DC.normalise_timestamps(mk([row("A", ts="2026-10-01T01:00:00Z", src="legacy_pos"), row("A", ts="2026-10-01 06:30:00", src="app"),
                                     row("B")]))
    kept, removed = DC.remove_duplicates(df)
    assert len(kept) == 2 and len(removed) == 1
    assert kept.set_index("order_id").loc["A", "source_system"] == "app"


def test_repeat_purchases_with_different_order_ids_are_kept():
    df = DC.normalise_timestamps(mk([row("A", gmv="500.0"), row("B", gmv="500.0")]))        # same customer/store/time/gmv, different ids
    kept, removed = DC.remove_duplicates(df)
    assert len(kept) == 2 and removed.empty


# ---- tests / statuses / refunds ---------------------------------------------------------------------
def test_test_orders_flagged():
    df = DC._typed(mk([row("O1"), row("T9", cust="C_TEST_QA", test="True")]))
    assert DC.flag_test_orders(df).tolist() == [False, True]


def test_refund_id_split_and_link():
    assert DC.split_refund_id(pd.Series(["O123-R", "O123"])).tolist() == ["O123", None] or pd.isna(DC.split_refund_id(pd.Series(["O123"])).iloc[0])
    delivered = pd.DataFrame({"order_id": ["O1"], "gmv": [200.0], "customer_id": ["C1"], "store_id": ["S"], "created_at_ist": [pd.Timestamp("2026-10-01 01:00")]})
    refunds = pd.DataFrame({"order_id": ["O1-R"], "gmv": [-120.0], "created_at_ist": [pd.Timestamp("2026-10-01 07:00")]})
    r = DC.link_refunds(refunds, delivered)
    assert r["link_found"].all() and r["refund_gmv"].iloc[0] == 120.0 and r["refund_fraction"].iloc[0] == pytest.approx(0.6)
    assert r["refund_lag_hours"].iloc[0] == pytest.approx(6.0)


def test_clean_orders_end_to_end_small():
    rows = [row("O1"), row("O1", ts="2026-10-01 01:00:00"), row("O2", city="BLR"), row("O2-R", city="BLR", status="REFUNDED", gmv="-100.0", fee="0.0", dm=""),
            row("O3", status="CANCELLED", dm=""), row("T1", cust="C_TEST_QA", test="True", gmv="1.0")]
    res = DC.clean_orders(mk(rows))
    assert set(res.delivered["order_id"]) == {"O1", "O2"}               # refund, cancelled, test, duplicate all excluded
    assert len(res.removed_duplicates) == 1 and len(res.removed_tests) == 1
    assert res.refunds["original_order_id"].tolist() == ["O2"] and res.refunds["refund_gmv"].iloc[0] == 100.0
    assert len(res.cancelled) == 1


# ---- real data -------------------------------------------------------------------------------------
def test_real_data_counts(ctx):
    e = ctx.clean.extras
    assert e["n_raw_rows"] == 340249
    assert e["n_duplicate_rows_removed"] == 3702
    assert e["n_utc_raw_rows"] == 102224
    assert len(ctx.clean.delivered) == 316981
    assert ctx.clean.delivered["order_id"].is_unique
    assert set(ctx.clean.delivered["city"]) == {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}


def test_real_refunds_not_counted_as_orders_and_all_linked(ctx):
    assert ctx.clean.refunds["link_found"].all()
    assert not ctx.clean.delivered["order_id"].str.endswith("-R").any()
    assert ctx.clean.extras["timezone_evidence"]["share_of_pairs_exactly_minus_330_min"] == 1.0
