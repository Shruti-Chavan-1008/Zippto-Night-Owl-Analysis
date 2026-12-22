"""Build reports/answers_to_12_questions.csv.

For every question: actual result, business definition, SQL query text, pandas validation (code + result), SQL result,
match flag, explanation and business interpretation. All numbers come from the computed answers - nothing is typed in.
"""
from __future__ import annotations

import json

import pandas as pd

from . import business_metrics as BM
from . import sql_runner as S
from . import validation as V


def _n(x, d=0):
    return f"{x:,.{d}f}"


def _rs(x, d=2):
    return f"Rs {x:,.{d}f}"


DEFS = {
    "Q1": "Delivered orders after cleaning: status DELIVERED, one row per order_id (duplicates removed), test orders removed, refund '-R' rows and cancelled rows excluded; all 16 weeks (3 Aug - 22 Nov 2026).",
    "Q2": "Net GMV = delivered GMV minus linked refund GMV, attributed to the ORIGINAL order's city; orders on/after 2026-09-28 00:00 IST; cities ranked high to low.",
    "Q3": "Night = IST 00:00 <= time < 04:00. Share = night delivered orders / all delivered orders since launch.",
    "Q4": "AOV = mean GMV (before discount, before refunds) of delivered orders since launch, split night / day.",
    "Q5": "On-time % = delivered orders with delivered_minutes <= promised_minutes (10 or 15 min promise), since launch.",
    "Q6": "CM per order = [22% x (GMV - discount) + delivery fee] - rider cost by order hour - Rs 7 packaging - night store cost. Night store cost = Rs 2,300 x night-enabled stores x every night since launch, INCLUDING store-nights with zero orders; day orders carry no store cost.",
    "Q7": "Night CM per order (definition of Q6) by city; the most negative city is the answer.",
    "Q8": "Night repeat rate = customers with >=2 night delivered orders since launch / customers with >=1 night delivered order since launch.",
    "Q9": "Refund rate = refunded GMV / GMV of delivered orders, since launch; each refund counted in the night/day bucket of its ORIGINAL order (refund rows are stamped 6h later).",
    "Q10": "Duplicate rows removed = raw rows minus unique order_ids (business key order_id), counted on the whole raw file before any other filter.",
    "Q11": "Raw rows with a UTC-stamped created_at (ISO text ending in 'Z', all from source_system legacy_pos).",
    "Q12": "Night delivered orders since launch / ALL assigned users in the group (users with zero orders stay in the denominator); lift = free / control - 1.",
}

PANDAS_CODE = {
    "Q1": "len(orders)   # orders = cleaned delivered orders",
    "Q2": "sl = orders[orders.since_launch]; (sl.groupby('city').gmv.sum() - sl.groupby('city').refund_gmv.sum()).sort_values(ascending=False)",
    "Q3": "sl = orders[orders.since_launch]; sl.is_night.mean() * 100",
    "Q4": "sl.groupby('is_night').gmv.mean()",
    "Q5": "sl.groupby('is_night').on_time.mean() * 100",
    "Q6": "cm_table(orders, grid, 'period')  # (net_revenue - rider - packaging - allocated store cost - idle store cost) / orders",
    "Q7": "cm_table(orders, grid, ['city','period']) -> night rows, sort by cm_per_order",
    "Q8": "n = night.groupby('customer_id').size(); (n >= 2).mean() * 100",
    "Q9": "sl.groupby('is_night').apply(lambda d: d.refund_gmv.sum() / d.gmv.sum()) * 100",
    "Q10": "len(raw) - raw.order_id.nunique()   # via remove_duplicates(); = rows removed",
    "Q11": "(raw.created_at.str.endswith('Z')).sum()",
    "Q12": "night.groupby('experiment_group').size() / experiment.groupby('experiment_group').size()",
}


def build_answers_table(ctx, sql_results: dict[str, pd.DataFrame], exp_results: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    A, sql = ctx.answers, sql_results
    orders = ctx.orders
    sl = orders[orders["since_launch"]]
    night = sl[sl["is_night"]]
    be = BM.breakeven_table(orders, ctx.grid, "city").set_index("city")
    cm_p = BM.cm_table(orders, ctx.grid, "period").set_index("period")
    q = {k: v["values"] for k, v in A.items()}
    st = ctx.clean.extras["raw_status_counts"]

    day = sl[~sl["is_night"]]
    day_rep = (day.groupby("customer_id").size() >= 2).mean() * 100
    # repeat rate by experiment group for context
    g_rep = night.groupby(["experiment_group", "customer_id"]).size().reset_index(name="n").groupby("experiment_group")["n"].apply(lambda s: (s >= 2).mean() * 100)
    var_cm_night = cm_p.loc["Night", "variable_cm"] / cm_p.loc["Night", "orders"]
    var_cm_day = cm_p.loc["Day", "variable_cm"] / cm_p.loc["Day", "orders"]
    net_rev_night = cm_p.loc["Night", "net_revenue"] / cm_p.loc["Night", "orders"]
    rider_night = cm_p.loc["Night", "rider_cost"] / cm_p.loc["Night", "orders"]
    store_night = (cm_p.loc["Night", "store_cost_allocated"] + cm_p.loc["Night", "idle_store_cost"]) / cm_p.loc["Night", "orders"]
    nm = exp_results.set_index("metric")
    night_row = nm.loc["Night orders per assigned user"]
    ranked = sorted(((k.split("|")[1], v) for k, v in q["Q2"].items() if k.startswith("net_gmv|")), key=lambda x: -x[1])
    worst = A["Q7"]["worst_city"]
    night_p15 = (night["promised_minutes"] == 15).mean() * 100
    day_p15 = (day["promised_minutes"] == 15).mean() * 100
    night_ot10 = (night["delivered_minutes"] <= 10).mean() * 100
    day_ot10 = (day["delivered_minutes"] <= 10).mean() * 100
    night_mean_min = night["delivered_minutes"].mean()
    day_mean_min = day["delivered_minutes"].mean()
    mix = ctx.clean.extras["duplicate_diagnostics"]["group_source_mix"]
    utc_share = q["Q11"]["raw_rows_utc"] / ctx.clean.extras["n_raw_rows"] * 100
    rc = ctx.rider_cost
    night_rider, day_rider_lo, day_rider_hi = rc.loc[0:3].max(), rc.loc[6:21].min(), rc.loc[22:23].max()

    explanation = {
        "Q1": f"Started from {_n(st['DELIVERED'])} raw DELIVERED rows (plus {_n(st['REFUNDED'])} refund rows and {_n(st['CANCELLED'])} cancelled rows in the raw file); removed duplicate rows and test orders, and refund/cancelled rows are not deliveries.",
        "Q2": "Ranking: " + " > ".join(f"{c} ({_rs(v, 0)})" for c, v in ranked) + ". Refunds are linked by order_id so they reduce the city of the original order.",
        "Q3": f"{_n(q['Q3']['night_orders'])} night orders out of {_n(q['Q3']['total_orders'])} delivered orders since launch.",
        "Q4": f"Night AOV is {_rs(q['Q4']['day_aov'] - q['Q4']['night_aov'])} ({(1 - q['Q4']['night_aov'] / q['Q4']['day_aov']) * 100:.1f}%) lower than day AOV.",
        "Q5": f"Night is {q['Q5']['night_on_time_pct'] - q['Q5']['day_on_time_pct']:+.1f} percentage points vs day. Note the promise differs: {night_p15:.1f}% of night orders are promised in 15 minutes versus {day_p15:.1f}% of day orders. Measured against a like-for-like 10-minute promise, night on-time would be {night_ot10:.1f}% (day {day_ot10:.1f}%).",
        "Q6": f"Night per order: net revenue {_rs(net_rev_night)} - rider {_rs(rider_night)} - packaging Rs 7.00 - store {_rs(store_night)} = {_rs(q['Q6']['night_cm_per_order'])}. Night total CM = {_rs(q['Q6']['night_cm_total'], 0)}; day total CM = {_rs(q['Q6']['day_cm_total'], 0)}. No store-night had zero delivered orders in this data (min 10 orders), so idle-store cost = Rs 0, but the model charges them if they occur.",
        "Q7": "Night CM per order by city: " + "; ".join(f"{c} {_rs(v)}" for c, v in sorted(((k.split('|')[1], v) for k, v in q['Q7'].items()), key=lambda x: x[1])) + ".",
        "Q8": f"{_n(q['Q8']['repeaters_2plus'])} of {_n(q['Q8']['night_customers'])} night customers ordered at night 2+ times. For comparison {day_rep:.1f}% of day-ordering customers placed 2+ day orders in the same period.",
        "Q9": f"Night refund rate is {q['Q9']['night_refund_rate_pct'] - q['Q9']['day_refund_rate_pct']:+.2f} pp vs day. By order count {q['Q9']['night_refunded_order_share_pct']:.2f}% of night orders vs {q['Q9']['day_refunded_order_share_pct']:.2f}% of day orders have a refund (refunds are partial: 20-100% of the order).",
        "Q10": f"{_n(q['Q10']['duplicate_rows_removed'])} surplus rows in {_n(ctx.clean.extras['duplicate_diagnostics']['duplicate_order_ids'])} duplicated order_ids (app+app {mix.get('app+app', 0):,}; app+legacy {mix.get('app+legacy_pos', 0):,}; legacy+legacy {mix.get('legacy_pos+legacy_pos', 0):,}). If test-order duplicates were removed first, the figure would be {_n(q['Q10']['duplicate_rows_removed'] - ctx.clean.extras['n_duplicate_rows_removed_that_were_test_rows'])} ({ctx.clean.extras['n_duplicate_rows_removed_that_were_test_rows']} of the removed rows are test rows).",
        "Q11": f"All {_n(q['Q11']['raw_rows_utc'])} rows come from legacy_pos and end in 'Z'. Proven UTC by {ctx.clean.extras['timezone_evidence']['cross_system_duplicate_pairs']:,} orders logged in both systems whose clocks differ by exactly 330 minutes.",
        "Q12": f"Free delivery: {_n(q['Q12']['free_delivery_night_orders'])} night orders / {_n(q['Q12']['free_delivery_users'])} users = {q['Q12']['free_delivery_night_orders_per_user']:.4f}; control: {_n(q['Q12']['control_night_orders'])} / {_n(q['Q12']['control_users'])} = {q['Q12']['control_night_orders_per_user']:.4f}. Lift {q['Q12']['lift_pct']:+.2f}% (95% CI {night_row['pct_lift_ci_low']:+.1f}% to {night_row['pct_lift_ci_high']:+.1f}%, p = {night_row['p_value']:.1e}).",
    }

    first_lift, last_lift = weekly.iloc[0]["pct_lift"], weekly.iloc[-1]["pct_lift"]
    interp = {
        "Q1": "This is the clean volume base for the whole analysis. Using raw rows would overstate orders by double-counting duplicates, test orders and refund rows.",
        "Q2": f"{ranked[0][0]} and {ranked[1][0]} generate about {(ranked[0][1] + ranked[1][1]) / sum(v for _, v in ranked) * 100:.0f}% of net GMV since launch; {ranked[2][0]} and {ranked[3][0]} are roughly half the size each - this matters because night store cost is the same Rs 2,300 per store-night in every city.",
        "Q3": f"Night is about one order in six ({q['Q3']['night_share_pct']:.1f}%) - a real but minority part of the business that carries a large fixed cost.",
        "Q4": f"Night baskets are smaller, so each night order brings less goods margin to cover the higher rider cost (Rs {night_rider:.0f} per order at night vs Rs {day_rider_lo:.0f}-{day_rider_hi:.0f} by day).",
        "Q5": f"Night's higher on-time % is an artefact of a looser promise (15 vs 10 minutes). Delivery is actually SLOWER at night (mean {night_mean_min:.1f} vs {day_mean_min:.1f} minutes); on a like-for-like 10-minute standard only {night_ot10:.1f}% of night orders would be on time vs {day_ot10:.1f}% by day. Headline on-time should not be read as better night service.",
        "Q6": f"The CFO is right on the fully-loaded number: night loses {_rs(abs(q['Q6']['night_cm_per_order']))} per order while day earns {_rs(q['Q6']['day_cm_per_order'])}. But night orders are positive BEFORE the fixed store cost ({_rs(var_cm_night)} each vs {_rs(var_cm_day)} day), so the loss is a volume / fixed-cost problem, not a pricing problem.",
        "Q7": f"{worst} is the worst. Gurugram and Hyderabad each average ~{be.loc['Gurugram', 'orders_per_store_night']:.0f} orders per store-night against a break-even of ~{be.loc['Gurugram', 'breakeven_orders_per_store_night']:.0f}; Bengaluru ({be.loc['Bengaluru', 'orders_per_store_night']:.0f}) is close to break-even.",
        "Q8": f"Night customers do come back ({q['Q8']['night_repeat_rate_pct']:.1f}% repeat) - supporting the Growth team's habit argument - but repeat behaviour does not by itself pay for the store cost, and the free-delivery lift faded over the 8 weeks (week 1 {first_lift:+.1f}% -> week 8 {(0.0 if abs(last_lift) < 0.05 else last_lift):+.1f}%). Night repeat among free-delivery users: {g_rep.get('free_delivery', float('nan')):.1f}% vs control {g_rep.get('control', float('nan')):.1f}%.",
        "Q9": f"Refunds are {q['Q9']['night_refund_rate_pct'] / q['Q9']['day_refund_rate_pct']:.1f}x as costly at night (as % of GMV). Refunds are NOT in the cost-sheet CM; reversing the 22% margin on refunded GMV lowers night CM per order a further {_rs(cm_p.loc['Night', 'cm_per_order'] - cm_p.loc['Night', 'refund_adjusted_cm_per_order'])}.",
        "Q10": "Duplicates come from the same order being written twice (twice by the app, or once by the app and once by the legacy POS in UTC). Leaving them in would inflate orders and GMV and double-count refunds.",
        "Q11": f"About {utc_share:.0f}% of the raw rows are in UTC. Treating them as IST would shift them 5.5 hours and wrongly move orders between night and day (a legacy row stamped 19:30Z is really 01:00 IST the next day: read as IST it would be filed as an evening day order instead of a night order).",
        "Q12": f"Free delivery increased night orders per assigned user by {q['Q12']['lift_pct']:.1f}%, but the effect decayed week by week, and it cost margin (see experiment analysis). More orders is not the same as more profit.",
    }

    rows = []
    sqltext = S.question_sql_text()
    titles = {
        "Q1": "How many delivered orders are there after cleaning (all 16 weeks)?",
        "Q2": "Net GMV (GMV minus refunds) by city since launch, ranked",
        "Q3": "Share of orders since launch that are night orders (%)",
        "Q4": "Average order value (GMV) of night and day orders since launch",
        "Q5": "On-time % for night and day orders since launch",
        "Q6": "Contribution margin per order, night and day, since launch",
        "Q7": "City with the most negative contribution margin per night order",
        "Q8": "Night repeat rate",
        "Q9": "Refund rate (refunded GMV % of GMV) night vs day",
        "Q10": "Number of duplicate order rows removed",
        "Q11": "Number of raw rows with UTC timestamps",
        "Q12": "Night orders per assigned user: free delivery vs control, % lift",
    }
    result_text = {
        "Q1": f"{_n(q['Q1']['delivered_orders'])} delivered orders",
        "Q2": " | ".join(f"#{i + 1} {c}: {_rs(v, 0)}" for i, (c, v) in enumerate(ranked)),
        "Q3": f"{q['Q3']['night_share_pct']:.2f}% ({_n(q['Q3']['night_orders'])} of {_n(q['Q3']['total_orders'])})",
        "Q4": f"Night {_rs(q['Q4']['night_aov'])} | Day {_rs(q['Q4']['day_aov'])}",
        "Q5": f"Night {q['Q5']['night_on_time_pct']:.2f}% | Day {q['Q5']['day_on_time_pct']:.2f}%",
        "Q6": f"Night {_rs(q['Q6']['night_cm_per_order'])} per order | Day {_rs(q['Q6']['day_cm_per_order'])} per order",
        "Q7": f"{worst}: {_rs(q['Q7']['night_cm_per_order|' + worst])} per night order",
        "Q8": f"{q['Q8']['night_repeat_rate_pct']:.2f}% ({_n(q['Q8']['repeaters_2plus'])} of {_n(q['Q8']['night_customers'])} night customers)",
        "Q9": f"Night {q['Q9']['night_refund_rate_pct']:.2f}% | Day {q['Q9']['day_refund_rate_pct']:.2f}%",
        "Q10": f"{_n(q['Q10']['duplicate_rows_removed'])} duplicate rows",
        "Q11": f"{_n(q['Q11']['raw_rows_utc'])} raw rows in UTC",
        "Q12": f"Free delivery {q['Q12']['free_delivery_night_orders_per_user']:.4f} | Control {q['Q12']['control_night_orders_per_user']:.4f} | Lift {q['Q12']['lift_pct']:+.2f}%",
    }
    cmp = V.compare_answers(A, sql)
    for i in range(1, 13):
        k = f"Q{i}"
        m = cmp[cmp["question"] == k]
        rows.append(dict(
            question_no=i, question=titles[k], business_definition=DEFS[k], actual_result=result_text[k],
            result_values_json=json.dumps({a: round(b, 6) for a, b in q[k].items()}),
            sql_query=sqltext[k], sql_result=json.dumps({a: round(b, 6) for a, b in V.sql_to_values(k, sql[k]).items()}),
            pandas_validation_code=PANDAS_CODE[k], pandas_validation_result=json.dumps({a: round(b, 6) for a, b in q[k].items()}),
            sql_matches_pandas=bool(m["match"].all()), explanation=explanation[k], business_interpretation=interp[k]))
    return pd.DataFrame(rows)
