"""All exploratory / results charts (PNG) -> outputs/charts/.

What it does: draws 19 charts from the cleaned data and the analysis results (daily/weekly/city/hourly demand,
night vs day, AOV, refunds, delivery performance, contribution margin, repeat behaviour, experiment results, data quality).
Nothing is hard-coded: every bar is computed from the dataframes passed in.
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from . import business_metrics as BM
from . import config as C

NIGHT, DAY, FREE, CTRL, RED = "#3b3f9e", "#f2a900", "#d1495b", "#4a7c9b", "#c0392b"
sns.set_theme(style="whitegrid", context="notebook", font_scale=0.95)
plt.rcParams.update({"figure.dpi": 110, "savefig.dpi": 140, "axes.titleweight": "bold", "axes.titlesize": 12})


def _save(fig, name: str) -> str:
    path = C.CHARTS_DIR / name
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return str(path)


def _launch_line(ax, x=None):
    ax.axvline(C.LAUNCH_TS if x is None else x, color="grey", ls="--", lw=1)
    ax.annotate("night launch\n28 Sep", (C.LAUNCH_TS if x is None else x, ax.get_ylim()[1]), xytext=(4, -26),
                textcoords="offset points", fontsize=8, color="grey")


def make_all_charts(ctx, exp_results: pd.DataFrame, weekly: pd.DataFrame, group_totals: pd.DataFrame) -> list[str]:
    o, grid = ctx.orders, ctx.grid
    sl = o[o["since_launch"]]
    night, day = sl[sl["is_night"]], sl[~sl["is_night"]]
    out: list[str] = []

    # 01 daily orders -------------------------------------------------------------------------
    d = o.groupby(["order_date", "period"]).size().unstack(fill_value=0)
    fig, ax = plt.subplots(figsize=(11, 4.2))
    ax.plot(d.index, d.get("Day"), color=DAY, label="Day (04:00-24:00)")
    ax.plot(d.index, d.get("Night", pd.Series(0, index=d.index)), color=NIGHT, label="Night (00:00-04:00)")
    ax.set(title="Daily delivered orders", ylabel="orders per day", xlabel="")
    ax.legend(loc="center left"); _launch_line(ax)
    out.append(_save(fig, "01_daily_orders.png"))

    # 02 weekly orders ------------------------------------------------------------------------
    w = o.groupby(["week_no", "period"]).size().unstack(fill_value=0)
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.bar(w.index, w["Day"], color=DAY, label="Day")
    ax.bar(w.index, w.get("Night", 0), bottom=w["Day"], color=NIGHT, label="Night")
    ax.set(title="Weekly delivered orders (night adds ~3,700 orders a week from week 9)", xlabel="week (1 = 3 Aug 2026)", ylabel="orders")
    ax.set_xticks(w.index); ax.legend()
    out.append(_save(fig, "02_weekly_orders.png"))

    # 03 city orders --------------------------------------------------------------------------
    c = sl.groupby(["city", "period"]).size().unstack(fill_value=0).loc[C.CITIES]
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    c.plot(kind="bar", stacked=True, color=[DAY, NIGHT], ax=ax)
    for i, (_, r) in enumerate(c.iterrows()):
        ax.text(i, r.sum() * 1.01, f"night {r['Night'] / r.sum():.0%}", ha="center", fontsize=9)
    ax.set(title="Delivered orders by city since launch", xlabel="", ylabel="orders"); ax.tick_params(axis="x", rotation=0)
    out.append(_save(fig, "03_city_orders.png"))

    # 04 hourly demand ------------------------------------------------------------------------
    n_pre = o.loc[~o["since_launch"], "order_date"].nunique()
    n_post = sl["order_date"].nunique()
    hp = (o[~o["since_launch"]].groupby("hour").size() / n_pre).reindex(range(24), fill_value=0)
    hq = (sl.groupby("hour").size() / n_post).reindex(range(24), fill_value=0)
    fig, ax = plt.subplots(figsize=(10, 4.2))
    x = np.arange(24)
    ax.bar(x - 0.2, hp, 0.4, color="#9aa5b1", label="before launch (3 Aug-27 Sep)")
    ax.bar(x + 0.2, hq, 0.4, color=[NIGHT if h < 4 else DAY for h in x], label="since launch")
    ax.axvspan(-0.5, 3.5, color=NIGHT, alpha=0.07)
    ax.set(title="Hourly demand: average delivered orders per day, by IST hour", xlabel="hour of day (IST)", ylabel="orders per day")
    ax.set_xticks(x); ax.legend()
    out.append(_save(fig, "04_hourly_demand.png"))

    # 05 night vs day summary -----------------------------------------------------------------
    cm = BM.cm_table(o, grid, "period").set_index("period")
    fig, axes = plt.subplots(1, 4, figsize=(13, 3.6))
    vals = [("Share of orders (%)", [night.shape[0] / sl.shape[0] * 100, day.shape[0] / sl.shape[0] * 100], ".1f"),
            ("AOV (Rs, GMV)", [night["gmv"].mean(), day["gmv"].mean()], ".0f"),
            ("Mean delivery time (min)", [night["delivered_minutes"].mean(), day["delivered_minutes"].mean()], ".1f"),
            ("CM per order (Rs)", [cm.loc["Night", "cm_per_order"], cm.loc["Day", "cm_per_order"]], ".1f")]
    for ax, (t, v, f) in zip(axes, vals):
        bars = ax.bar(["Night", "Day"], v, color=[NIGHT, DAY])
        ax.set_title(t, fontsize=10); ax.axhline(0, color="k", lw=0.6)
        for b, val in zip(bars, v):
            ax.text(b.get_x() + b.get_width() / 2, val, format(val, f), ha="center", va="bottom" if val >= 0 else "top", fontsize=9)
    fig.suptitle("Night versus day since launch", fontweight="bold")
    out.append(_save(fig, "05_night_vs_day.png"))

    # 06 AOV ----------------------------------------------------------------------------------
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    a = sl.groupby(["city", "period"])["gmv"].mean().unstack().loc[C.CITIES]
    a.plot(kind="bar", color=[DAY, NIGHT], ax=axes[0]); axes[0].set(title="AOV by city since launch (Rs)", xlabel="", ylabel="Rs"); axes[0].tick_params(axis="x", rotation=0)
    wa = o.groupby(["week_no", "period"])["gmv"].mean().unstack()
    axes[1].plot(wa.index, wa["Day"], color=DAY, marker="o", label="Day"); axes[1].plot(wa.index, wa["Night"], color=NIGHT, marker="o", label="Night")
    axes[1].set(title="Weekly AOV (Rs)", xlabel="week"); axes[1].legend()
    out.append(_save(fig, "06_aov.png"))

    # 07 refund trend -------------------------------------------------------------------------
    r = o.groupby(["week_no", "period"]).apply(lambda g: g["refund_gmv"].sum() / g["gmv"].sum() * 100, include_groups=False).unstack()
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(r.index, r["Day"], color=DAY, marker="o", label="Day")
    ax.plot(r.index, r["Night"], color=NIGHT, marker="o", label="Night")
    ax.set(title="Refund rate by week (refunded GMV as % of GMV, attributed to original order)", xlabel="week", ylabel="%"); ax.legend()
    out.append(_save(fig, "07_refund_trend.png"))

    # 08 delivery performance -----------------------------------------------------------------
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    hm = sl.groupby("hour")["delivered_minutes"].mean()
    axes[0].bar(hm.index, hm.values, color=[NIGHT if h < 4 else DAY for h in hm.index])
    axes[0].set(title="Mean delivery time by hour since launch (min)", xlabel="hour (IST)", ylabel="minutes")
    ot = sl.groupby(["week_no", "period"])["on_time"].mean().unstack() * 100
    ot10 = sl.assign(le10=sl["delivered_minutes"] <= 10).groupby(["week_no", "period"])["le10"].mean().unstack() * 100
    axes[1].plot(ot.index, ot["Day"], color=DAY, marker="o", label="Day on-time (10-min promise)")
    axes[1].plot(ot.index, ot["Night"], color=NIGHT, marker="o", label="Night on-time (15-min promise)")
    axes[1].plot(ot10.index, ot10["Night"], color=NIGHT, ls="--", marker="x", label="Night within 10 min (like-for-like)")
    axes[1].set(title="Weekly on-time %", xlabel="week", ylabel="%"); axes[1].legend(fontsize=8)
    out.append(_save(fig, "08_delivery_performance.png"))

    # 09 CM waterfall per night order ---------------------------------------------------------
    n = cm.loc["Night", "orders"]
    steps = [("Net revenue", cm.loc["Night", "net_revenue"] / n), ("Rider", -cm.loc["Night", "rider_cost"] / n),
             ("Packaging", -cm.loc["Night", "packaging_cost"] / n),
             ("Night store\n(fixed)", -(cm.loc["Night", "store_cost_allocated"] + cm.loc["Night", "idle_store_cost"]) / n)]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=True)
    for ax, (per, label) in zip(axes, [("Night", "Night"), ("Day", "Day")]):
        nn = cm.loc[per, "orders"]
        s = [("Net revenue", cm.loc[per, "net_revenue"] / nn), ("Rider", -cm.loc[per, "rider_cost"] / nn),
             ("Packaging", -cm.loc[per, "packaging_cost"] / nn),
             ("Store\n(fixed)", -(cm.loc[per, "store_cost_allocated"] + cm.loc[per, "idle_store_cost"]) / nn)]
        cum = 0
        for i, (nm, v) in enumerate(s):
            ax.bar(i, v, bottom=cum if i else 0, color=("#2e8b57" if v > 0 else RED))
            ax.text(i, (cum + v if i else v) + (4 if v > 0 else -4), f"{v:+.1f}", ha="center", va="bottom" if v > 0 else "top", fontsize=9)
            cum = v if i == 0 else cum + v
        ax.bar(len(s), cum, color=NIGHT if per == "Night" else DAY)
        ax.text(len(s), cum + (4 if cum > 0 else -4), f"{cum:+.1f}", ha="center", va="bottom" if cum > 0 else "top", fontweight="bold")
        ax.set_xticks(range(len(s) + 1)); ax.set_xticklabels([x[0] for x in s] + ["CM"]); ax.axhline(0, color="k", lw=0.7)
        ax.set_title(f"{label}: contribution margin per order (Rs)")
    out.append(_save(fig, "09_cm_waterfall.png"))

    # 10 CM by city + break-even --------------------------------------------------------------
    cc = BM.cm_table(o, grid, ["city", "period"])
    cn = cc[cc["period"] == "Night"].set_index("city").loc[C.CITIES]
    be = BM.breakeven_table(o, grid, "city").set_index("city").loc[C.CITIES]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
    b = axes[0].bar(C.CITIES, cn["cm_per_order"], color=[RED if v < 0 else "#2e8b57" for v in cn["cm_per_order"]])
    for bar, v in zip(b, cn["cm_per_order"]):
        axes[0].text(bar.get_x() + bar.get_width() / 2, v, f"{v:.1f}", ha="center", va="top" if v < 0 else "bottom")
    axes[0].axhline(0, color="k", lw=0.7); axes[0].set(title="Night CM per order by city (Rs)")
    x = np.arange(4)
    axes[1].bar(x - 0.2, be["orders_per_store_night"], 0.4, color=NIGHT, label="actual orders per store-night")
    axes[1].bar(x + 0.2, be["breakeven_orders_per_store_night"], 0.4, color="#bbb", label="break-even orders (Rs 2,300 / variable CM)")
    axes[1].set_xticks(x); axes[1].set_xticklabels(C.CITIES); axes[1].legend(fontsize=8); axes[1].set(title="Volume vs break-even per night store")
    out.append(_save(fig, "10_cm_by_city_breakeven.png"))

    # 11 CM by hour ---------------------------------------------------------------------------
    h = sl.groupby("hour").agg(cm=("contribution_margin", "sum"), n=("order_id", "size"))
    h["cmo"] = h["cm"] / h["n"]
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.bar(h.index, h["cmo"], color=[NIGHT if i < 4 else DAY for i in h.index])
    ax.axhline(0, color="k", lw=0.7); ax.set(title="Contribution margin per order by hour (since launch, Rs)", xlabel="hour (IST)", ylabel="Rs per order")
    out.append(_save(fig, "11_cm_by_hour.png"))

    # 12 CM by week ---------------------------------------------------------------------------
    wk = o.groupby(["week_no", "period"])["contribution_margin"].sum().unstack(fill_value=0)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    axes[0].bar(wk.index, wk["Day"] / 1e6, color=DAY, label="Day CM")
    axes[0].bar(wk.index, wk["Night"] / 1e6, color=NIGHT, label="Night CM")
    axes[0].axhline(0, color="k", lw=0.6); axes[0].set(title="Weekly contribution margin (Rs million)", xlabel="week"); axes[0].legend()
    nwk = sl[sl["is_night"]].groupby("week_no")["contribution_margin"].sum()
    axes[1].bar(nwk.index, nwk / 1e3, color=RED); axes[1].set(title="Night contribution margin by week (Rs thousand)", xlabel="week")
    out.append(_save(fig, "12_cm_by_week.png"))

    # 13 CM by store --------------------------------------------------------------------------
    st = BM.cm_table(o[o["is_night"]], grid, ["store_id"]).set_index("store_id")
    st = st[st["orders"] > 0].sort_values("cm_per_order")
    colors = [RED if v < 0 else "#2e8b57" for v in st["cm_per_order"]]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    ax.barh(st.index, st["cm_per_order"], color=colors); ax.axvline(0, color="k", lw=0.7)
    ax.set(title="Night contribution margin per order by store (since launch, Rs)", xlabel="Rs per order")
    out.append(_save(fig, "13_cm_by_store.png"))

    # 14 repeat behaviour ---------------------------------------------------------------------
    per = night.groupby("customer_id").size()
    rep_city = night.groupby(["city", "customer_id"]).size().reset_index(name="n").groupby("city")["n"].apply(lambda s: (s >= 2).mean() * 100).loc[C.CITIES]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    vc = per.clip(upper=12).value_counts().sort_index()
    axes[0].bar(vc.index, vc.values, color=NIGHT); axes[0].set(title="Night customers by number of night orders (12 = 12+)", xlabel="night orders since launch", ylabel="customers")
    axes[1].bar(C.CITIES, rep_city.values, color=NIGHT)
    for i, v in enumerate(rep_city.values):
        axes[1].text(i, v, f"{v:.1f}%", ha="center", va="bottom")
    axes[1].set(title="Night repeat rate (2+ night orders) by city", ylim=(0, 100))
    out.append(_save(fig, "14_customer_repeat_behaviour.png"))

    # 15 experiment: night orders per user ----------------------------------------------------
    gm = exp_results.set_index("metric")
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    nrow = gm.loc["Night orders per assigned user"]
    axes[0].bar(["control", "free delivery"], [nrow["control"], nrow["free_delivery"]], color=[CTRL, FREE])
    axes[0].set_title(f"Night orders per assigned user\nlift {nrow['pct_lift']:+.1f}% (95% CI {nrow['pct_lift_ci_low']:+.1f} to {nrow['pct_lift_ci_high']:+.1f}%)", fontsize=10)
    crow = gm.loc["Night conversion: users with >=1 night order"]
    axes[1].bar(["control", "free delivery"], [crow["control"] * 100, crow["free_delivery"] * 100], color=[CTRL, FREE])
    axes[1].set_title(f"Users with >=1 night order (%)\np = {crow['p_value']:.2f} (not significant)", fontsize=10)
    arow = gm.loc["AOV - night orders (GMV, Rs)"]
    axes[2].bar(["control", "free delivery"], [arow["control"], arow["free_delivery"]], color=[CTRL, FREE])
    axes[2].set_title(f"Night AOV (Rs)\np = {arow['p_value']:.2f} (not significant)", fontsize=10)
    out.append(_save(fig, "15_experiment_results.png"))

    # 16 experiment: weekly (novelty) ---------------------------------------------------------
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
    axes[0].plot(weekly["week_no"], weekly["control_night_orders_per_user"], color=CTRL, marker="o", label="control")
    axes[0].plot(weekly["week_no"], weekly["free_night_orders_per_user"], color=FREE, marker="o", label="free delivery")
    axes[0].set(title="Weekly night orders per assigned user", xlabel="week"); axes[0].legend()
    se_pct = (weekly["ci_high"] - weekly["ci_low"]) / 2 / weekly["control_night_orders_per_user"] * 100
    axes[1].errorbar(weekly["week_no"], weekly["pct_lift"], yerr=se_pct, color=FREE, marker="o", capsize=3)
    axes[1].axhline(0, color="k", lw=0.7); axes[1].set(title="Weekly % lift of free delivery (approx. 95% CI)", xlabel="week", ylabel="% lift")
    out.append(_save(fig, "16_experiment_weekly_novelty.png"))

    # 17 experiment: margin -------------------------------------------------------------------
    keys = [("Contribution margin per assigned user - all orders (Rs)", "CM / user\n(all orders)"),
            ("Variable CM per assigned user (before fixed night store cost) - all orders (Rs)", "Variable CM / user\n(before store cost)"),
            ("Contribution margin per assigned user - night orders only (Rs)", "Night CM / user"),
            ("Contribution margin per assigned user - day orders only (Rs)", "Day CM / user")]
    fig, ax = plt.subplots(figsize=(9, 4.2))
    for i, (k, lab) in enumerate(keys):
        rr = gm.loc[k]
        err = [[rr["abs_diff"] - rr["ci_low"]], [rr["ci_high"] - rr["abs_diff"]]]
        ax.errorbar(i, rr["abs_diff"], yerr=err, fmt="o", color=RED if rr["ci_high"] < 0 else ("#2e8b57" if rr["ci_low"] > 0 else "grey"), capsize=5)
    ax.axhline(0, color="k", lw=0.7); ax.set_xticks(range(len(keys))); ax.set_xticklabels([k[1] for k in keys])
    ax.set(title="Free delivery minus control: margin difference per assigned user (Rs, 95% bootstrap CI)", ylabel="Rs per assigned user")
    out.append(_save(fig, "17_experiment_margin.png"))

    # 18 data quality funnel ------------------------------------------------------------------
    lg = ctx.clean.log
    stages = [("Raw rows", ctx.clean.extras["n_raw_rows"]), ("- duplicates", -int(lg.loc[lg.issue == "Duplicate order rows", "rows_removed"].iloc[0])),
              ("- test orders", -int(lg.loc[lg.issue == "Test orders (QA)", "rows_removed"].iloc[0])),
              ("- refund rows\n(linked, not orders)", -int(lg.loc[lg.issue == "Refunds as negative rows", "rows_removed"].iloc[0])),
              ("- cancelled", -int(lg.loc[lg.issue == "Cancelled orders", "rows_removed"].iloc[0]))]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    cum = 0
    for i, (nm, v) in enumerate(stages):
        if i == 0:
            ax.bar(i, v, color="#9aa5b1"); cum = v
        else:
            ax.bar(i, v, bottom=cum, color=RED); cum += v
        ax.text(i, (cum - v if i else v) if False else (v if i == 0 else cum - v) + 3000, f"{v:,}", ha="center", fontsize=9)
    ax.bar(len(stages), cum, color="#2e8b57"); ax.text(len(stages), cum + 3000, f"{cum:,}", ha="center", fontweight="bold")
    ax.set_xticks(range(len(stages) + 1)); ax.set_xticklabels([s[0] for s in stages] + ["Cleaned delivered\norders"])
    ax.set(title="From raw rows to cleaned delivered orders", ylabel="rows")
    out.append(_save(fig, "18_data_quality_funnel.png"))

    # 19 timezone evidence --------------------------------------------------------------------
    from .data_cleaning import parse_raw_timestamp
    rawdf = ctx.raw
    leg = rawdf[rawdf["source_system"] == C.LEGACY_SOURCE]
    wall = parse_raw_timestamp(leg["created_at"])
    status_ok = leg["status"] != "REFUNDED"
    fig, axes = plt.subplots(1, 2, figsize=(12, 4), sharey=True)
    axes[0].bar(range(24), wall[status_ok.values].dt.hour.value_counts().reindex(range(24), fill_value=0), color="#9aa5b1")
    axes[0].set(title="legacy_pos hour if read as IST (wrong)", xlabel="hour", ylabel="orders (non-refund rows)")
    ist = wall + C.IST_OFFSET
    axes[1].bar(range(24), ist[status_ok.values].dt.hour.value_counts().reindex(range(24), fill_value=0), color=NIGHT)
    axes[1].set(title="legacy_pos hour converted UTC -> IST (correct)", xlabel="hour")
    fig.suptitle("Why timestamps must be converted: legacy_pos demand only has a sensible daily shape after +05:30", fontsize=10)
    out.append(_save(fig, "19_timezone_evidence.png"))
    return out
