"""Export Power BI-ready tables to dashboard/dashboard_data/ (star schema + expected KPI values).

What it does: writes fact and dimension CSVs that match dashboard/data_model.md, and `expected_kpis.csv` - the
numbers the DAX measures must reproduce on an unfiltered report, so you can verify your Power BI build against
the validated Python/SQL results.
Questions served: all four dashboard pages (executive, night economics, customer behaviour, experiment).
"""
from __future__ import annotations

import pandas as pd

from . import business_metrics as BM
from . import config as C


def export_dashboard_data(ctx, exp_results: pd.DataFrame, weekly: pd.DataFrame) -> dict[str, int]:
    o, grid, users = ctx.orders, ctx.grid, ctx.users
    out = C.DASHBOARD_DIR
    sizes = {}

    def save(df, name):
        df.to_csv(out / name, index=False, date_format="%Y-%m-%d %H:%M:%S")
        sizes[name] = len(df)

    fact = o[["order_id", "customer_id", "store_id", "city", "created_at_ist", "order_date", "hour", "week_no",
              "is_night", "since_launch", "experiment_group", "gmv", "discount", "delivery_fee", "refund_gmv",
              "net_gmv", "net_revenue", "rider_cost", "packaging_cost", "store_cost_allocated", "contribution_margin", "variable_cm",
              "refund_adjusted_cm", "promised_minutes", "delivered_minutes", "on_time", "is_refunded"]].copy()
    for c in ["is_night", "since_launch", "on_time", "is_refunded"]:
        fact[c] = fact[c].astype(int)
    money = ["gmv", "discount", "delivery_fee", "refund_gmv", "net_gmv", "net_revenue", "rider_cost", "packaging_cost",
             "store_cost_allocated", "contribution_margin", "variable_cm", "refund_adjusted_cm"]
    fact[money] = fact[money].round(4)          # keeps the file small; sums still reconcile to < Rs 0.01
    save(fact, "fact_orders.csv")

    save(ctx.clean.refunds[["order_id", "original_order_id", "refund_gmv", "refund_fraction", "created_at_ist", "original_created_at_ist"]]
         .merge(o[["order_id", "city", "week_no", "period", "hour_band", "store_id"]].rename(columns={"order_id": "original_order_id"}), on="original_order_id", how="left"),
         "fact_refunds.csv")

    g = grid.copy()
    g["idle_store_cost"] = g["store_cost"].where(g["is_idle"], 0.0)
    g["is_idle"] = g["is_idle"].astype(int)
    g["period"] = "Night"
    save(g, "fact_store_night.csv")

    uc = users[["customer_id", "experiment_group", "city", "tenure_days", "pre_orders", "orders", "night_orders", "day_orders", "gmv",
                "cm", "night_cm", "vcm", "night_vcm", "converted", "night_converted"]].rename(columns={"orders": "orders_since_launch", "gmv": "gmv_since_launch", "cm": "cm_since_launch", "vcm": "variable_cm_since_launch"})
    save(uc, "fact_experiment_users.csv")

    post = o[o["since_launch"] & o["experiment_group"].isin(["free_delivery", "control"])]
    weeks = sorted(post["week_no"].unique())
    base = users.groupby(["city", "experiment_group"]).size().rename("assigned_users").reset_index().merge(pd.DataFrame({"week_no": weeks}), how="cross")
    n = post.groupby(["city", "experiment_group", "week_no"]).agg(orders=("order_id", "size"), cm=("contribution_margin", "sum"), vcm=("variable_cm", "sum"), gmv=("gmv", "sum")).reset_index()
    nn = post[post["is_night"]].groupby(["city", "experiment_group", "week_no"]).agg(night_orders=("order_id", "size"), night_cm=("contribution_margin", "sum"), night_vcm=("variable_cm", "sum")).reset_index()
    wk = base.merge(n, how="left", on=["city", "experiment_group", "week_no"]).merge(nn, how="left", on=["city", "experiment_group", "week_no"]).fillna(0)
    save(wk, "fact_experiment_week_city.csv")

    save(ctx.stores.assign(night_enabled=ctx.stores["night_enabled"].astype(int)), "dim_store.csv")
    save(pd.DataFrame({"city": C.CITIES}), "dim_city.csv")
    wd = pd.DataFrame({"week_no": range(1, 17)})
    wd["week_start"] = C.DATA_START_DATE + pd.to_timedelta((wd["week_no"] - 1) * 7, unit="D")
    wd["week_label"] = "W" + wd["week_no"].astype(str).str.zfill(2)
    wd["phase"] = wd["week_start"].apply(lambda d: "Since launch" if d >= C.LAUNCH_TS else "Before launch")
    save(wd, "dim_week.csv")
    hr = pd.DataFrame({"hour": range(24)})
    hr["hour_band"] = hr["hour"].map(C.hour_band)
    hr["is_night"] = (hr["hour"] < 4).astype(int)
    hr["period"] = hr["is_night"].map({1: "Night", 0: "Day"})
    hr["hour_band_sort"] = hr["hour_band"].map({b: i for i, b in enumerate(C.HOUR_BAND_ORDER)})
    hr["rider_cost_per_order"] = hr["hour"].map(ctx.rider_cost)
    save(hr, "dim_hour.csv")
    save(pd.DataFrame({"experiment_group": ["control", "free_delivery"]}), "dim_experiment_group.csv")
    dates = pd.DataFrame({"order_date": pd.date_range(C.DATA_START_DATE, o["order_date"].max())})
    dates["week_no"] = ((dates["order_date"] - C.DATA_START_DATE).dt.days // 7 + 1)
    dates["day_name"] = dates["order_date"].dt.day_name()
    dates["since_launch"] = (dates["order_date"] >= C.LAUNCH_TS.normalize()).astype(int)
    save(dates, "dim_date.csv")

    save(exp_results, "summary_experiment_results.csv")
    save(weekly, "summary_experiment_weekly.csv")
    save(BM.cm_table(o, grid, "city"), "summary_cm_by_city.csv")
    return sizes


def expected_kpis(ctx, exp_results: pd.DataFrame) -> pd.DataFrame:
    """Reference values for DAX validation (unfiltered report)."""
    o = ctx.orders
    sl = o[o["since_launch"]]
    cm = BM.cm_table(o, ctx.grid, "period").set_index("period")
    a = ctx.answers
    rows = [
        ("Delivered orders (all 16 weeks)", len(o), "[Delivered Orders]"),
        ("GMV (all 16 weeks, Rs)", o["gmv"].sum(), "[GMV]"),
        ("Refund GMV (all 16 weeks, Rs)", o["refund_gmv"].sum(), "[Refund GMV]"),
        ("Net GMV (all 16 weeks, Rs)", o["net_gmv"].sum(), "[Net GMV]"),
        ("AOV (all 16 weeks, Rs)", o["gmv"].mean(), "[AOV]"),
        ("Delivered orders since launch", len(sl), "[Orders Since Launch]"),
        ("Night order share since launch (%)", a["Q3"]["values"]["night_share_pct"], "[Night Order Share %]"),
        ("Night AOV since launch (Rs)", a["Q4"]["values"]["night_aov"], "[Night AOV]"),
        ("Day AOV since launch (Rs)", a["Q4"]["values"]["day_aov"], "[Day AOV]"),
        ("Night on-time % since launch", a["Q5"]["values"]["night_on_time_pct"], "[Night On-Time %]"),
        ("Day on-time % since launch", a["Q5"]["values"]["day_on_time_pct"], "[Day On-Time %]"),
        ("Night CM per order since launch (Rs)", a["Q6"]["values"]["night_cm_per_order"], "[Night CM per Order]"),
        ("Day CM per order since launch (Rs)", a["Q6"]["values"]["day_cm_per_order"], "[Day CM per Order]"),
        ("Night CM total since launch (Rs)", a["Q6"]["values"]["night_cm_total"], "[Night CM]"),
        ("Total CM since launch (Rs)", cm["contribution_margin"].sum(), "[Contribution Margin]"),
        ("Night repeat rate (%)", a["Q8"]["values"]["night_repeat_rate_pct"], "[Night Repeat Rate %]"),
        ("Night refund rate (%)", a["Q9"]["values"]["night_refund_rate_pct"], "[Night Refund Rate %]"),
        ("Day refund rate (%)", a["Q9"]["values"]["day_refund_rate_pct"], "[Day Refund Rate %]"),
        ("Free-delivery night orders per assigned user", a["Q12"]["values"]["free_delivery_night_orders_per_user"], "[Night Orders per Assigned User] with group=free_delivery"),
        ("Control night orders per assigned user", a["Q12"]["values"]["control_night_orders_per_user"], "[Night Orders per Assigned User] with group=control"),
        ("Night orders lift (%)", a["Q12"]["values"]["lift_pct"], "[Night Orders Lift %]"),
    ]
    for k, v in a["Q7"]["values"].items():
        rows.append((f"Night CM per order - {k.split('|')[1]} (Rs)", v, "[Night CM per Order] with city filter"))
    return pd.DataFrame(rows, columns=["kpi", "expected_value", "dax_measure"])
