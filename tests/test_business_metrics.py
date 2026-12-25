"""Night/day rule, launch boundary, contribution margin arithmetic, store-night cost (incl. zero-order nights), reconciliation."""
import numpy as np
import pandas as pd
import pytest

from src import business_metrics as BM
from src import config as C
from src import feature_engineering as FE

COST = {"gross_margin_on_goods": 0.22, "packaging_cost_per_order": 7.0, "night_store_cost_per_store_per_night_inr": 2300.0}
RIDER = pd.Series({h: (58.0 if h < 4 else 34.0) for h in range(24)})
STORES = pd.DataFrame({"store_id": ["S1", "S2"], "city": ["Mumbai", "Mumbai"], "night_enabled": [True, True]})
EXP = pd.DataFrame({"customer_id": ["C1", "C2"], "experiment_group": ["control", "free_delivery"]})


def orders_df(rows):
    d = pd.DataFrame(rows, columns=["order_id", "customer_id", "store_id", "city", "created_at_ist", "gmv", "discount", "delivery_fee",
                                    "promised_minutes", "delivered_minutes"])
    d["created_at_ist"] = pd.to_datetime(d["created_at_ist"])
    return d


def featurise(d, refunds=None):
    ref = refunds if refunds is not None else pd.DataFrame({"original_order_id": [], "refund_gmv": []})
    return FE.build_order_features(d, ref, STORES, EXP, COST, RIDER)


def test_night_boundaries():
    d = featurise(orders_df([("a", "C1", "S1", "Mumbai", "2026-10-01 00:00:00", 100, 0, 0, 15, 10),
                             ("b", "C1", "S1", "Mumbai", "2026-10-01 03:59:59", 100, 0, 0, 15, 10),
                             ("c", "C1", "S1", "Mumbai", "2026-10-01 04:00:00", 100, 0, 0, 10, 10),
                             ("d", "C1", "S1", "Mumbai", "2026-09-30 23:59:59", 100, 0, 0, 10, 10)])).set_index("order_id")
    assert d.loc[["a", "b"], "is_night"].all() and not d.loc[["c", "d"], "is_night"].any()


def test_launch_boundary_and_week_numbers():
    d = featurise(orders_df([("a", "C1", "S1", "Mumbai", "2026-09-27 23:59:59", 100, 0, 0, 10, 9),
                             ("b", "C1", "S1", "Mumbai", "2026-09-28 00:00:00", 100, 0, 0, 15, 9),
                             ("c", "C1", "S1", "Mumbai", "2026-08-03 06:00:00", 100, 0, 0, 10, 9)])).set_index("order_id")
    assert not d.loc["a", "since_launch"] and d.loc["b", "since_launch"]
    assert d.loc["c", "week_no"] == 1 and d.loc["b", "week_no"] == 9 and d.loc["a", "week_no"] == 8


def test_net_revenue_and_rider_cost_formula():
    d = featurise(orders_df([("a", "C1", "S1", "Mumbai", "2026-10-01 01:00:00", 1000, 100, 25, 15, 12)])).iloc[0]
    assert d["net_revenue"] == pytest.approx(0.22 * (1000 - 100) + 25)       # 223.0
    assert d["rider_cost"] == 58.0 and d["packaging_cost"] == 7.0 and d["on_time"]


def test_refund_linked_and_not_double_counted_in_net_revenue():
    refunds = pd.DataFrame({"original_order_id": ["a"], "refund_gmv": [300.0]})
    d = featurise(orders_df([("a", "C1", "S1", "Mumbai", "2026-10-01 01:00:00", 1000, 0, 0, 15, 12)]), refunds).iloc[0]
    assert d["refund_gmv"] == 300.0 and d["net_gmv"] == 700.0
    assert d["net_revenue"] == pytest.approx(0.22 * 1000)                      # refund is NOT inside net revenue


def test_cm_hand_calculation_with_store_cost_split():
    # one night, store S1 has 2 orders -> each carries 1150 of the 2300; S2 has zero orders but is still charged
    d = featurise(orders_df([("a", "C1", "S1", "Mumbai", "2026-09-28 01:00:00", 1000, 0, 25, 15, 12),
                             ("b", "C2", "S1", "Mumbai", "2026-09-28 02:00:00", 1000, 0, 0, 15, 12)]))
    ob, grid = BM.build_unit_economics_base(d, STORES, COST)
    assert len(grid) == 2 and grid["is_idle"].sum() == 1                       # S2's night is idle but present
    a = ob.set_index("order_id").loc["a"]
    assert a["store_cost_allocated"] == pytest.approx(1150.0)
    assert a["contribution_margin"] == pytest.approx(0.22 * 1000 + 25 - 58 - 7 - 1150)
    cm = BM.cm_table(ob, grid, "period").set_index("period").loc["Night"]
    assert cm["idle_store_cost"] == 2300.0
    # total night CM = revenue - costs - FULL 4600 store cost (2 stores x 1 night)
    assert cm["contribution_margin"] == pytest.approx(ob["net_revenue"].sum() - 2 * 58 - 2 * 7 - 4600)
    assert cm["cm_per_order"] == pytest.approx(cm["contribution_margin"] / 2)


def test_cost_reconciliation_with_idle_store_nights():
    d = featurise(orders_df([("a", "C1", "S1", "Mumbai", "2026-09-28 01:00:00", 1000, 0, 25, 15, 12),
                             ("b", "C2", "S1", "Mumbai", "2026-09-29 01:00:00", 800, 50, 0, 15, 12)]))
    ob, grid = BM.build_unit_economics_base(d, STORES, COST)
    rec = BM.reconcile_costs(ob, grid, COST, RIDER)
    assert rec["reconciled"].all()
    assert grid["store_cost"].sum() == 2 * 2 * 2300                              # 2 stores x 2 nights (to last data date)


def test_day_orders_carry_no_store_cost():
    d = featurise(orders_df([("a", "C1", "S1", "Mumbai", "2026-10-01 12:00:00", 500, 0, 15, 10, 9)]))
    ob, _ = BM.build_unit_economics_base(d, STORES, COST)
    assert ob["store_cost_allocated"].iloc[0] == 0.0


def test_hour_band_mapping():
    assert C.hour_band(0) == "Night 00-01" and C.hour_band(3) == "Night 03-04" and C.hour_band(4) == "Early 04-06"
    assert C.hour_band(12) == "Afternoon 12-17" and C.hour_band(23) == "Late 22-24"


def test_real_data_business_answers(ctx):
    q = {k: v["values"] for k, v in ctx.answers.items()}
    assert q["Q1"]["delivered_orders"] == 316981
    assert q["Q3"]["night_orders"] == 29343 and q["Q3"]["total_orders"] == 173726
    assert q["Q6"]["night_cm_per_order"] < 0 < q["Q6"]["day_cm_per_order"]
    assert ctx.answers["Q7"]["worst_city"] == "Hyderabad"
    assert q["Q10"]["duplicate_rows_removed"] == 3702 and q["Q11"]["raw_rows_utc"] == 102224


def test_real_data_cost_reconciliation(ctx):
    rec = BM.reconcile_costs(ctx.orders, ctx.grid, ctx.cost_sheet, ctx.rider_cost)
    assert rec["reconciled"].all()
    assert len(ctx.grid) == 16 * 56 and ctx.grid["store_cost"].sum() == 16 * 56 * 2300
