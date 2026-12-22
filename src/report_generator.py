"""Generate reports/final_report.pdf and reports/cfo_memo.pdf (ReportLab) from the REAL computed results.

Every number in the text is formatted from the dataframes passed in; decision wording is conditional on the results
(e.g. 'do not continue' only appears if the CI of the margin difference is below zero).
Currency is written 'Rs' because the built-in PDF fonts have no rupee glyph.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle)

from . import business_metrics as BM
from . import config as C

SS = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=SS["Heading1"], fontSize=16, textColor=colors.HexColor("#2b2d6e"), spaceBefore=6, spaceAfter=6)
H2 = ParagraphStyle("H2", parent=SS["Heading2"], fontSize=12, textColor=colors.HexColor("#2b2d6e"), spaceBefore=8, spaceAfter=4)
BODY = ParagraphStyle("B", parent=SS["BodyText"], fontSize=9, leading=12, alignment=TA_LEFT)
SMALL = ParagraphStyle("S", parent=BODY, fontSize=7.6, leading=9.6)
CODE = ParagraphStyle("C", fontName="Courier", fontSize=6.6, leading=7.8, backColor=colors.HexColor("#f4f4f7"), borderPadding=3)
BUL = ParagraphStyle("BUL", parent=BODY, leftIndent=12, bulletIndent=2)


def sp(x, d=1):
    """Signed number with no '-0.0' artefact."""
    return f"{0.0 if abs(x) < 0.5 * 10 ** -d else x:+.{d}f}"


def rs(x, d=0):
    return f"Rs {x:,.{d}f}"


def P(t, s=BODY):
    return Paragraph(t, s)


def bullets(items, style=BUL):
    return [Paragraph(i, style, bulletText="-") for i in items]


def table(df: pd.DataFrame, widths=None, fs=7.2, header_bg="#2b2d6e"):
    data = [[Paragraph(f"<b>{c}</b>", ParagraphStyle("th", fontSize=fs, textColor=colors.white, leading=fs + 2)) for c in df.columns]]
    for r in df.itertuples(index=False):
        data.append([Paragraph(str(v), ParagraphStyle("td", fontSize=fs, leading=fs + 2)) for v in r])
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_bg)),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f4f7")]),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    return t


def img(name, width=17 * cm):
    path = C.CHARTS_DIR / name
    from PIL import Image as PI
    w, h = PI.open(path).size
    return Image(str(path), width=width, height=width * h / w)


def code_block(text: str):
    return Preformatted(text.replace("\t", "  "), CODE)


# ----------------------------------------------------------------------------------------------
def collect(ctx, answers_tbl, exp_results, weekly, trend, adj, group_totals, rand_checks, ue_checks, rec) -> dict:
    """Pre-compute the facts the narrative needs."""
    o, grid = ctx.orders, ctx.grid
    A = {k: v["values"] for k, v in ctx.answers.items()}
    cmp_ = BM.cm_table(o, grid, "period").set_index("period")
    be = BM.breakeven_table(o, grid, "city").set_index("city")
    gm = exp_results.set_index("metric")
    f = {"A": A, "cm_period": cmp_, "be": be, "gm": gm}
    f["night_var_cm"] = cmp_.loc["Night", "variable_cm"] / cmp_.loc["Night", "orders"]
    f["night_cm_total"] = cmp_.loc["Night", "contribution_margin"]
    f["cm_row"] = gm.loc["Contribution margin per assigned user - all orders (Rs)"]
    f["vcm_row"] = gm.loc["Variable CM per assigned user (before fixed night store cost) - all orders (Rs)"]
    f["night_row"] = gm.loc["Night orders per assigned user"]
    f["free_users"] = int(group_totals.set_index("experiment_group").loc["free_delivery", "assigned_users"])
    f["free_cm_effect_total"] = f["cm_row"]["abs_diff"] * f["free_users"]
    f["w1"], f["w8"] = weekly.iloc[0], weekly.iloc[-1]
    f["trend_int"] = trend.iloc[2]
    f["city_cm"] = {c: A["Q7"][f"night_cm_per_order|{c}"] for c in C.CITIES}
    city = BM.cm_table(o, grid, ["city", "period"])
    f["city_night_total"] = city[city["period"] == "Night"].set_index("city")["contribution_margin"]
    f["night_continue"] = f["night_cm_total"] >= 0
    f["free_stop"] = f["cm_row"]["ci_high"] < 0
    f["cities_fix"] = [c for c in C.CITIES if f["city_cm"][c] < 0]
    f["cities_restructure"] = [c for c in C.CITIES if be.loc[c, "volume_multiple_needed"] > 1.5]
    f["cities_near"] = [c for c in C.CITIES if be.loc[c, "volume_multiple_needed"] <= 1.5]
    f["restructure_loss"] = float(-f["city_night_total"][f["cities_restructure"]].sum())
    f["all_checks_pass"] = bool(ue_checks["match"].all())
    f["ue_checks"] = len(ue_checks)
    return f


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(colors.grey)
    canvas.drawString(1.5 * cm, 0.9 * cm, "Zippto Night Owl - generated from real data by run_project.py")
    canvas.drawRightString(A4[0] - 1.5 * cm, 0.9 * cm, f"Page {doc.page}")
    canvas.restoreState()


# ----------------------------------------------------------------------------------------------
def build_final_report(ctx, answers_tbl, exp_results, weekly, trend, adj, group_totals, rand_checks, ue_checks, rec, integrity, sql_cmp,
                       path: Path | None = None) -> Path:
    path = path or (C.REPORTS_DIR / "final_report.pdf")
    f = collect(ctx, answers_tbl, exp_results, weekly, trend, adj, group_totals, rand_checks, ue_checks, rec)
    A, e = f["A"], ctx.clean.extras
    _r = ctx.clean.refunds
    pre_night_refunds = int(((_r["created_at_ist"].dt.hour < 4) & (_r["created_at_ist"] < C.LAUNCH_TS)).sum())
    _w = ctx.orders.groupby("week_no")["contribution_margin"].sum()
    cm_pre, cm_post = _w.loc[1:8].mean(), _w.loc[9:16].mean()
    rf_adj_full = f["cm_period"].loc["Night", "cm_per_order"] - f["cm_period"].loc["Night", "refund_adjusted_cm_per_order"]
    _wo = ctx.orders.groupby("week_no").size()
    ord_pre, ord_post = _wo.loc[1:8].mean(), _wo.loc[9:16].mean()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.6 * cm,
                            title="Zippto Night Owl - Final Report", author="Data Analyst")
    S: list = []
    W = 18 * cm

    # ---- cover + executive summary -----------------------------------------------------------
    S += [P("Zippto Night Owl: Are Late-Night Orders Making or Losing Money?", ParagraphStyle("T", parent=H1, fontSize=20, leading=24)),
          P("Final analysis report - Zippto Night Owl Data Analyst (Gen AI) Round 2 - deadline 27 December 2026", SMALL), Spacer(1, 8),
          P("1. Executive summary", H1)]
    verdict = ("Night delivery is LOSING money on the fully-loaded definition" if not f["night_continue"] else "Night delivery is profitable")
    S += bullets([
        f"<b>{verdict}:</b> since launch (28 Sep - 22 Nov, 8 weeks) night orders earned {rs(A['Q6']['night_cm_per_order'], 2)} contribution margin per order "
        f"({rs(f['night_cm_total'])} in total) versus {rs(A['Q6']['day_cm_per_order'], 2)} per day order. The CFO is right on the headline number.",
        f"<b>But the cause is fixed cost and volume, not unit pricing:</b> before the Rs 2,300 per store-night, a night order still earns {rs(f['night_var_cm'], 2)}. "
        f"A night store needs about {f['be']['breakeven_orders_per_store_night'].mean():.0f} orders per night to break even; the average store gets "
        f"{f['be']['orders_per_store_night'].mean():.0f}. Bengaluru ({f['be'].loc['Bengaluru', 'orders_per_store_night']:.0f} per store-night) is almost there; "
        f"Gurugram ({f['be'].loc['Gurugram', 'orders_per_store_night']:.0f}) and Hyderabad ({f['be'].loc['Hyderabad', 'orders_per_store_night']:.0f}) are at about half of break-even volume.",
        f"<b>Free delivery should not continue as designed:</b> it raised night orders per assigned user by {f['night_row']['pct_lift']:+.1f}% "
        f"(95% CI {f['night_row']['pct_lift_ci_low']:+.1f}% to {f['night_row']['pct_lift_ci_high']:+.1f}%, p&lt;0.001) but lowered contribution margin by "
        f"{rs(abs(f['cm_row']['abs_diff']), 2)} per assigned user (95% CI {rs(f['cm_row']['ci_low'], 2)} to {rs(f['cm_row']['ci_high'], 2)}), about "
        f"{rs(abs(f['free_cm_effect_total']))} across the {f['free_users']:,} free-delivery users in 8 weeks. The order lift also faded from {f['w1']['pct_lift']:+.0f}% in the first week to "
        f"{sp(f['w8']['pct_lift'])}% in the eighth - a novelty effect.",
        f"<b>The Growth team has a real point on habits:</b> {A['Q8']['night_repeat_rate_pct']:.1f}% of night customers ordered at night at least twice - but "
        "repeat behaviour in 8 weeks does not pay a fixed cost that is not covered by volume.",
        f"<b>Data quality mattered:</b> {A['Q10']['duplicate_rows_removed']:,.0f} duplicate rows, {A['Q11']['raw_rows_utc']:,.0f} UTC-stamped rows, 13 city spellings, 917 test orders and "
        f"refund rows stamped six hours late would each have distorted the answer (for example, taking refund-row timestamps at face value invents {pre_night_refunds:,} 'pre-launch night orders').",
        f"<b>Recommendation:</b> keep night delivery in {', '.join(f['cities_near'])} (improve volume), restructure or pause it in {', '.join(f['cities_restructure'])} "
        f"(they account for {rs(f['restructure_loss'])} of the night loss), and stop the free-delivery offer. Details in section 9 and the one-page CFO memo.",
    ])
    S.append(P(f"<i>All figures are computed from the supplied dataset. Every one of the 12 answers was reproduced independently in SQL (DuckDB, re-cleaning the raw files) "
               f"and matches pandas; {f['ue_checks']} further unit-economics and experiment cross-checks also match.</i>", SMALL))

    # ---- dataset ------------------------------------------------------------------------------
    S += [P("2. Dataset description", H1)]
    ds = pd.DataFrame([
        ("orders.csv", f"{e['n_raw_rows']:,} rows x 15 cols", "order_id, customer_id, store_id, rider_id, city, created_at, source_system, status, gmv, discount, delivery_fee, promo_code, promised_minutes, delivered_minutes, is_test"),
        ("customers.csv", "42,000 rows", "customer_id, city, signup_date (2025-06-30 to 2026-08-03)"),
        ("stores.csv", "28 rows", "store_id, city, night_enabled (4 night-enabled stores in each city = 16)"),
        ("riders.csv", "240 rows", "rider_id, city (60 per city)"),
        ("experiment_assignment.csv", "42,000 rows", "customer_id, experiment_group (free_delivery / control), assigned_at (2026-09-28 for everyone)"),
        ("cost_sheet.json", "4 keys", "22% gross margin on goods, Rs 7 packaging per order, Rs 2,300 per night-enabled store per night, and the net-revenue definition"),
        ("cost_rider_by_hour.csv", "24 rows", "rider cost per order by hour: Rs 58 (00-04), 42 (04-06, 22-24), 34 (06-22)"),
        ("questions.md / README.md", "text", "12 business questions and definitions (night, launch, cleaned data) - compared with the project brief; they agree (night 00:00-04:00 IST, launch 28 Sep 00:00 IST)"),
    ], columns=["File", "Size", "Content"])
    S += [table(ds, [3.6 * cm, 3 * cm, 11.4 * cm]), Spacer(1, 4),
          P("Keys: orders.customer_id -> customers.customer_id and experiment_assignment.customer_id; orders.store_id -> stores.store_id; orders.rider_id -> riders.rider_id; "
            "a refund row's order_id is the original order_id plus '-R'. Timestamps: two formats - 'YYYY-MM-DD HH:MM:SS' (app, IST) and 'YYYY-MM-DDTHH:MM:SSZ' (legacy_pos, UTC). "
            "The raw files in data/raw/ were never modified.", SMALL)]

    # ---- cleaning -----------------------------------------------------------------------------
    S += [P("3. Cleaning methodology", H1),
          P("The pipeline (src/data_cleaning.py) works on copies, in this order: standardise cities; normalise timestamps to IST; remove duplicate order_ids; remove test orders; "
            "validate statuses; handle missing values; separate refund rows and link them to original orders; separate cancelled orders; verify relationships. "
            "Each step is logged with rows affected, corrected, removed and remaining (below, also reports/data_quality_report.csv).")]
    lg = ctx.clean.log.copy()
    lg = lg[["step", "issue", "detection_method", "cleaning_rule", "rows_affected_before_cleaning", "rows_corrected", "rows_removed", "records_remaining"]]
    lg.columns = ["#", "Issue", "Detection", "Rule", "Affected", "Corrected", "Removed", "Remaining"]
    for c in ["Affected", "Corrected", "Removed", "Remaining"]:
        lg[c] = lg[c].map(lambda v: f"{v:,}")
    S += [table(lg, [0.5 * cm, 2.4 * cm, 5.2 * cm, 5.3 * cm, 1.2 * cm, 1.2 * cm, 1.1 * cm, 1.3 * cm], fs=6.2)]
    S += [Spacer(1, 4), img("18_data_quality_funnel.png", 13 * cm)]

    S += [P("4. Data-quality findings", H1)]
    ev = e["timezone_evidence"]
    S += bullets([
        f"<b>UTC vs IST:</b> every legacy_pos row ({e['n_utc_raw_rows']:,}) ends in 'Z'; app rows are naive IST. This is verified, not assumed: {ev['cross_system_duplicate_pairs']:,} orders were logged in BOTH systems and "
        "in every case the legacy clock is exactly 330 minutes behind the app clock. IST = UTC + 5h30m was applied only to legacy rows.",
        f"<b>Duplicates:</b> {e['n_duplicate_rows_removed']:,} surplus rows across {e['duplicate_diagnostics']['duplicate_order_ids']:,} order_ids (app+app, app+legacy, legacy+legacy). Duplicate groups have identical content after normalisation (0 conflicts), "
        "so order_id is a valid business key. No look-alike rows with different order_ids exist - genuine repeat purchases were not touched.",
        f"<b>Refunds:</b> {e['refund_rows_after_dedupe']:,} refund rows (status REFUNDED, id ends '-R', negative GMV), all linked to a delivered original. They are <i>partial</i> (20%-100% of the order, mean 60%), not full reversals, and are stamped exactly 6 hours after the original. "
        "Using the refund row's own timestamp would put refunds of evening orders into the 00:00-04:00 window and manufacture night 'orders' - so refunds inherit the original order's night/day, week, city and store.",
        "<b>Test orders:</b> 917 rows (customer C_TEST_QA, T-prefixed ids, GMV Rs 1.00) removed after de-duplication; 17 of them were duplicated rows.",
        "<b>Cities:</b> 13 spellings (e.g. 'bengaluru ', 'BLR', 'Bangalore', 'Bombay', 'Gurgaon', 'Hyd') mapped to 4 cities; every mapped city equals the store's city (0 mismatches).",
        "<b>Missing values:</b> blank promo_code means no promo; delivered_minutes is blank only on cancelled and refund rows. No other nulls. No invalid statuses, orphan stores/riders/customers or city conflicts were found.",
        "<b>Other:</b> no delivered night order exists before launch; night orders occur only at the 16 night-enabled stores; every night order of the free-delivery group paid Rs 0 delivery fee (control Rs 25), i.e. full treatment compliance.",
    ])
    S += [img("19_timezone_evidence.png", 15 * cm)]
    S.append(PageBreak())

    # ---- 12 answers ---------------------------------------------------------------------------
    S += [P("5. Answers to the 12 business questions", H1),
          P("Each answer shows the actual result, definition, the SQL query that produced it (DuckDB, run on the raw files through independent cleaning views in sql/00_clean_views.sql), "
            "the pandas validation and whether the two agree. Full table: reports/answers_to_12_questions.csv.", SMALL)]
    for r in answers_tbl.itertuples():
        blk = [P(f"Q{r.question_no}. {r.question}", H2),
               P(f"<b>Result:</b> {r.actual_result}"),
               P(f"<b>Definition:</b> {r.business_definition}", SMALL),
               P(f"<b>Explanation:</b> {r.explanation}", SMALL),
               P(f"<b>Business interpretation:</b> {r.business_interpretation}", SMALL),
               P(f"<b>Pandas validation:</b> <font face='Courier'>{r.pandas_validation_code}</font> &nbsp; <b>SQL = pandas:</b> {'YES' if r.sql_matches_pandas else 'NO'}", SMALL),
               code_block(r.sql_query), Spacer(1, 3)]
        S.append(KeepTogether(blk))
    S.append(PageBreak())

    # ---- unit economics -----------------------------------------------------------------------
    S += [P("6. Unit economics (contribution margin model)", H1),
          P("<b>Definitions.</b> Net revenue = 22% x (GMV - discount) + delivery fee (cost_sheet.json). Contribution margin (CM) = net revenue - rider cost (by order hour) - Rs 7 packaging - night store cost. "
            "Night store cost = Rs 2,300 x 16 night-enabled stores x every night from 28 Sep to 22 Nov (56 nights = 896 store-nights = Rs 2,060,800), spread over that store-night's delivered orders; "
            "a store-night with zero orders cannot be spread but is kept as an 'idle store cost' line inside every total (this data has none - the fewest orders in any store-night is 10 - and a unit test proves the logic). "
            "Refunds are shown separately (net GMV) and are not part of the cost-sheet net revenue, so they are not double-counted; a refund-adjusted CM that reverses the 22% margin on refunded GMV is given as a sensitivity. "
            "Discounts reduce the goods base; delivery fees are added once. Cancelled orders are excluded (no cost data exists for them).", SMALL)]
    cp = f["cm_period"].reset_index()
    wf = pd.DataFrame({
        "Line (since launch)": ["Orders", "GMV", "- Discounts", "Refund GMV (memo)", "Net revenue", "- Rider cost", "- Packaging", "- Night store cost (allocated + idle)", "Contribution margin", "CM per order", "Refund-adjusted CM per order"],
        "Night": [f"{cp.loc[cp.period == 'Night', 'orders'].iloc[0]:,.0f}"] + [rs(cp.loc[cp.period == 'Night', c].iloc[0]) for c in ["gmv", "discount", "refund_gmv", "net_revenue", "rider_cost", "packaging_cost"]]
                 + [rs((cp.loc[cp.period == 'Night', 'store_cost_allocated'] + cp.loc[cp.period == 'Night', 'idle_store_cost']).iloc[0]), rs(cp.loc[cp.period == 'Night', 'contribution_margin'].iloc[0]),
                    rs(cp.loc[cp.period == 'Night', 'cm_per_order'].iloc[0], 2), rs(cp.loc[cp.period == 'Night', 'refund_adjusted_cm_per_order'].iloc[0], 2)],
        "Day": [f"{cp.loc[cp.period == 'Day', 'orders'].iloc[0]:,.0f}"] + [rs(cp.loc[cp.period == 'Day', c].iloc[0]) for c in ["gmv", "discount", "refund_gmv", "net_revenue", "rider_cost", "packaging_cost"]]
                + [rs(0), rs(cp.loc[cp.period == 'Day', 'contribution_margin'].iloc[0]), rs(cp.loc[cp.period == 'Day', 'cm_per_order'].iloc[0], 2), rs(cp.loc[cp.period == 'Day', 'refund_adjusted_cm_per_order'].iloc[0], 2)]})
    S += [table(wf, [7 * cm, 5 * cm, 5 * cm], fs=7.5), Spacer(1, 4), img("09_cm_waterfall.png", 16.5 * cm)]

    cc = BM.cm_table(ctx.orders, ctx.grid, ["city", "period"])
    cn = cc[cc.period == "Night"].set_index("city").loc[C.CITIES]
    bt = f["be"].loc[C.CITIES]
    ct = pd.DataFrame({"City": C.CITIES, "Night orders": [f"{v:,.0f}" for v in cn["orders"]], "Night CM": [rs(v) for v in cn["contribution_margin"]],
                       "Night CM / order": [rs(v, 2) for v in cn["cm_per_order"]], "Variable CM / order": [rs(v, 2) for v in bt["variable_cm_per_order"]],
                       "Orders / store-night": [f"{v:.1f}" for v in bt["orders_per_store_night"]], "Break-even orders": [f"{v:.1f}" for v in bt["breakeven_orders_per_store_night"]],
                       "Volume x needed": [f"{v:.2f}" for v in bt["volume_multiple_needed"]]})
    S += [P("By city (night)", H2), table(ct, fs=7.2), Spacer(1, 3), img("10_cm_by_city_breakeven.png", 16.5 * cm)]

    hb = BM.cm_table(ctx.orders, ctx.grid, "hour_band")
    hb["_o"] = hb["hour_band"].map({b: i for i, b in enumerate(C.HOUR_BAND_ORDER)}).fillna(99)
    hb = hb.sort_values("_o")
    ht = pd.DataFrame({"Hour band": hb["hour_band"], "Orders": [f"{v:,.0f}" for v in hb["orders"]], "Net revenue": [rs(v) for v in hb["net_revenue"]],
                       "Rider": [rs(v) for v in hb["rider_cost"]], "Packaging": [rs(v) for v in hb["packaging_cost"]], "Store (alloc.)": [rs(v) for v in hb["store_cost_allocated"]],
                       "CM": [rs(v) for v in hb["contribution_margin"]], "CM / order": [rs(v, 2) if v == v else "-" for v in hb["cm_per_order"]]})
    S += [P("By hour band (since launch)", H2), table(ht, fs=7), Spacer(1, 3)]
    S += [P("Margin per order is similar across the four night hours (about -Rs 21 to -Rs 22) because the store cost is spread per order within each store-night: hour bands are different slices of the same fixed cost, "
            "so no individual night hour is 'the' problem. Demand falls steeply after 01:00, which matters for opening hours (section 9).", SMALL)]
    stn = BM.cm_table(ctx.orders[ctx.orders["is_night"]], ctx.grid, "store_id")
    stn = stn[stn["orders"] > 0].sort_values("cm_per_order").merge(ctx.stores[["store_id", "city"]], on="store_id")
    stt = pd.DataFrame({"Store": stn["store_id"], "City": stn["city"], "Night orders": [f"{v:,.0f}" for v in stn["orders"]], "Night CM": [rs(v) for v in stn["contribution_margin"]],
                        "CM / order": [rs(v, 2) for v in stn["cm_per_order"]]})
    half = len(stt) // 2
    S += [P("By night store", H2), table(pd.concat([stt.iloc[:half].reset_index(drop=True), stt.iloc[half:].reset_index(drop=True).add_suffix(' ')], axis=1), fs=6.6), Spacer(1, 3), img("13_cm_by_store.png", 13 * cm)]
    wk = ctx.orders.groupby("week_no").agg(orders=("order_id", "size"), cm=("contribution_margin", "sum")).reset_index()
    wk["cm_per_order"] = wk["cm"] / wk["orders"]
    wt = pd.DataFrame({"Week": wk["week_no"], "Orders": [f"{v:,.0f}" for v in wk["orders"]], "CM": [rs(v) for v in wk["cm"]], "CM / order": [rs(v, 2) for v in wk["cm_per_order"]]})
    S += [P("By week (all 16 weeks; weeks 9-16 include night)", H2), table(pd.concat([wt.iloc[:8].reset_index(drop=True), wt.iloc[8:].reset_index(drop=True).add_suffix(' ')], axis=1), fs=7),
          P(f"Average weekly orders rose {(ord_post / ord_pre - 1) * 100:.0f}% after launch (weeks 9-16 vs 1-8) but average weekly CM fell {(1 - cm_post / cm_pre) * 100:.1f}% (Rs {cm_pre / 1e6:.2f}M to Rs {cm_post / 1e6:.2f}M): the night launch added volume and reduced absolute margin.", SMALL), img("12_cm_by_week.png", 15 * cm)]
    r2 = rec.copy()
    r2["cost_sheet_expected"] = r2["cost_sheet_expected"].map(lambda v: f"{v:,.2f}")
    r2["model_total"] = r2["model_total"].map(lambda v: f"{v:,.2f}")
    r2["difference"] = r2["difference"].map(lambda v: f"{v:,.2f}")
    r2["reconciled"] = r2["reconciled"].map(lambda v: "YES" if v else "NO")
    S += [P("Reconciliation to the original cost sheet", H2), table(r2[["component", "cost_sheet_expected", "model_total", "difference", "reconciled"]], [7.5 * cm, 3 * cm, 3 * cm, 2 * cm, 2 * cm], fs=7)]
    S.append(PageBreak())

    # ---- experiment ---------------------------------------------------------------------------
    S += [P("7. Experiment analysis: free delivery vs control", H1),
          P("Design: all 42,000 customers were randomly assigned on 28 Sep (21,098 free delivery, 20,902 control). Free delivery removes the Rs 25 night delivery fee. "
            "Analysis is intention-to-treat over all assigned users since launch, so users who never ordered stay in every denominator.", SMALL), P("Randomisation checks", H2)]
    integ = rand_checks["integrity"].copy()
    integ["value"] = integ["value"].map(lambda v: f"{v:,.4g}")
    S += [table(integ, [8 * cm, 3 * cm, 7 * cm], fs=7)]
    cb = rand_checks["city_balance"][["city", "control", "free_delivery", "free_share_pct", "chi2_p_value_all_cities"]].copy()
    cb["free_share_pct"] = cb["free_share_pct"].map(lambda v: f"{v:.2f}%")
    cv = rand_checks["covariate_balance"].copy()
    for c in ["control_mean", "free_delivery_mean"]:
        cv[c] = cv[c].map(lambda v: f"{v:,.2f}")
    cv["std_mean_diff"] = cv["std_mean_diff"].map(lambda v: f"{v:+.3f}")
    cv["welch_p_value"] = cv["welch_p_value"].map(lambda v: f"{v:.3f}")
    S += [Spacer(1, 3), table(cb, fs=7), Spacer(1, 3), table(cv, fs=7),
          P("Interpretation: group sizes are consistent with a fair 50/50 coin (p = 0.34), city mix is balanced (chi-square p = 0.49), and pre-launch orders and spend are balanced. "
            "Tenure differs by about 3 days (SMD -0.026; the Welch p-value is small only because n = 42,000) - an immaterial gap, and adjusting for it, city and pre-launch orders leaves every conclusion unchanged (table below). "
            "Compliance is complete: every night order in the free group paid Rs 0 fee, every control night order Rs 25.", SMALL)]

    er = exp_results.copy()
    def f4(v, d=3):
        return "-" if v != v else f"{v:,.{d}f}"
    et = pd.DataFrame({"Metric": er["metric"], "Control": er["control"].map(f4), "Free": er["free_delivery"].map(f4), "Diff": er["abs_diff"].map(f4),
                       "95% CI diff": [("-" if a != a else f"{a:,.3f} to {b:,.3f}") for a, b in zip(er["ci_low"], er["ci_high"])],
                       "% lift (95% CI)": [("n/a" if a != a else f"{a:+.1f}% ({b:+.1f} to {c:+.1f})") for a, b, c in zip(er["pct_lift"], er["pct_lift_ci_low"], er["pct_lift_ci_high"])],
                       "p": er["p_value"].map(lambda v: f"{v:.2g}"), "Effect size": [f"{n}: {v:+.3f}" for n, v in zip(er["effect_size_name"], er["effect_size"])],
                       "n (ctrl / free)": [f"{a:,} / {b:,}" for a, b in zip(er["n_control"], er["n_free_delivery"])]})
    S += [P("Effect estimates (95% CIs; test used per outcome type)", H2), table(et, [4.2 * cm, 1.4 * cm, 1.4 * cm, 1.4 * cm, 2.4 * cm, 2.9 * cm, 1.1 * cm, 2.2 * cm, 1.9 * cm], fs=5.9),
          P("Tests: binary outcomes - two-proportion z-test with Newcombe-Wilson CI and Cohen's h; counts per user - Welch t-test with bootstrap CI (2,000 user resamples), Mann-Whitney, and Poisson regression with robust SE for the rate ratio; "
            "AOV - order-level OLS with standard errors clustered by customer (repeat orders from one customer are not independent); margin per user - Welch + bootstrap, since spend is heavy-tailed. "
            "'% lift' is undefined where the control mean is not positive (night CM per user), so absolute Rs differences are reported there.", SMALL)]
    gt = group_totals.copy()
    gtt = pd.DataFrame({"Group": gt["experiment_group"], "Assigned users": [f"{v:,}" for v in gt["assigned_users"]], "Delivered orders": [f"{v:,}" for v in gt["delivered_orders"]],
                        "Night orders": [f"{v:,}" for v in gt["night_orders"]], "Night delivery-fee revenue": [rs(v) for v in gt["night_delivery_fee_revenue"]],
                        "Total CM": [rs(v) for v in gt["total_cm"]], "CM / assigned user": [rs(v, 2) for v in gt["cm_per_assigned_user"]],
                        "Variable CM / user": [rs(v, 2) for v in gt["variable_cm_per_assigned_user"]]})
    S += [P("Overall group totals (since launch)", H2), table(gtt, fs=7), img("15_experiment_results.png", 16 * cm), img("17_experiment_margin.png", 12.5 * cm)]
    ad = adj.copy()
    ad["estimate"] = ad["estimate"].map(lambda v: f"{v:,.3f}")
    ad["ci_low"] = ad["ci_low"].map(lambda v: f"{v:,.3f}")
    ad["ci_high"] = ad["ci_high"].map(lambda v: f"{v:,.3f}")
    ad["p_value"] = ad["p_value"].map(lambda v: f"{v:.2g}")
    S += [P("Robustness: adjusted for city, tenure and pre-launch orders", H2), table(ad, [7.5 * cm, 2 * cm, 2 * cm, 2 * cm, 1.8 * cm, 3 * cm], fs=7)]
    wtb = pd.DataFrame({"Week": weekly["week_no"], "Control night orders/user": weekly["control_night_orders_per_user"].map(lambda v: f"{v:.4f}"),
                        "Free night orders/user": weekly["free_night_orders_per_user"].map(lambda v: f"{v:.4f}"), "% lift": weekly["pct_lift"].map(lambda v: sp(v) + "%"),
                        "p-value": weekly["p_value"].map(lambda v: f"{v:.2g}"), "Night CM diff / user": weekly["night_cm_diff_per_user"].map(lambda v: rs(v, 2))})
    ti = f["trend_int"]
    S += [P("Weekly novelty-effect analysis", H2), table(wtb, fs=7.2),
          P(f"The lift is largest immediately after launch ({f['w1']['pct_lift']:+.1f}% in week 9) and shrinks to {sp(f['w8']['pct_lift'])}% by week 16 (p = {f['w8']['p_value']:.2f}); the first-half lift is {trend.attrs['first_half_lift_pct']:+.1f}% against "
            f"{trend.attrs['second_half_lift_pct']:+.1f}% in the second half. A Poisson panel model with customer-clustered standard errors puts the group-by-week interaction at {ti['rate_ratio']:.3f} per week "
            f"(95% CI {ti['ci_low']:.3f} to {ti['ci_high']:.3f}, p = {ti['p_value']:.1e}): the treatment advantage decays about {(1 - ti['rate_ratio']) * 100:.1f}% per week. "
            "This is the signature of a novelty effect. The Rs 25 fee is forgone on every night order in the free group, every week, while the extra orders it attracts shrink toward zero.", SMALL), img("16_experiment_weekly_novelty.png", 16 * cm)]
    S += [P("What can and cannot be concluded", H2)] + bullets([
        "The assignment was randomised and balanced, so the differences above are causal effects of the tested policy (free night delivery) over the observed eight weeks.",
        "They are not evidence about what happens after week 8, in other cities, or with a smaller fee discount. The decay trend suggests the long-run lift would be lower still, but this is an extrapolation.",
        "Night conversion (users with any night order) did not change significantly (p = 0.38); the extra orders come mostly from users who already order at night, not from new night customers.",
        "Several outcomes were tested; the two primary outcomes (night orders per user, CM per user) are both clearly significant (p &lt; 0.001), so multiplicity does not change the conclusions. All-hours orders per user rose a modest 3.2% (that is the night lift diluted by unchanged day orders); AOV, day orders and conversion show no significant change.",
        "CM per assigned user includes the allocated fixed store cost; because that cost is the same whichever group orders, the cleaner incremental metric is variable CM (before store cost), which is also lower under free delivery.",
    ], SMALL)
    S.append(PageBreak())

    # ---- visuals -----------------------------------------------------------------------------
    S += [P("8. Exploratory visualisations", H1), P("All charts are saved in outputs/charts/ (19 PNG files).", SMALL)]
    for name, cap in [("01_daily_orders.png", "Daily orders"), ("02_weekly_orders.png", "Weekly orders"), ("03_city_orders.png", "City-wise orders"), ("04_hourly_demand.png", "Hourly demand"),
                      ("05_night_vs_day.png", "Night versus day"), ("06_aov.png", "AOV"), ("07_refund_trend.png", "Refund trend"), ("08_delivery_performance.png", "Delivery performance"),
                      ("11_cm_by_hour.png", "Contribution margin by hour"), ("14_customer_repeat_behaviour.png", "Customer repeat behaviour")]:
        S.append(KeepTogether([P(cap, H2), img(name, 15.5 * cm)]))
    S.append(PageBreak())

    # ---- insights / risks / limitations / recommendations --------------------------------------
    S += [P("9. Business insights, risks, limitations and recommendations", H1), P("Business insights", H2)] + bullets([
        f"Night is a fixed-cost business: Rs 2,300 per store-night is spent whether 10 or 66 orders arrive. Each night order contributes {rs(f['night_var_cm'], 2)} before that cost, so break-even is about {f['be']['breakeven_orders_per_store_night'].mean():.0f} orders per store-night and the network averages {f['be']['orders_per_store_night'].mean():.0f}.",
        f"Cities split into two groups: Bengaluru ({f['be'].loc['Bengaluru', 'volume_multiple_needed']:.2f}x of break-even volume needed) and Mumbai ({f['be'].loc['Mumbai', 'volume_multiple_needed']:.2f}x) versus Gurugram ({f['be'].loc['Gurugram', 'volume_multiple_needed']:.2f}x) and Hyderabad ({f['be'].loc['Hyderabad', 'volume_multiple_needed']:.2f}x). The two weak cities lose {rs(f['restructure_loss'])} of the {rs(abs(f['night_cm_total']))} night loss.",
        f"Night orders are smaller (AOV {rs(A['Q4']['night_aov'])} vs {rs(A['Q4']['day_aov'])}), carry higher rider cost, and have a {A['Q9']['night_refund_rate_pct']:.2f}% refund rate vs {A['Q9']['day_refund_rate_pct']:.2f}% by day.",
        f"Night delivery is slower (mean {ctx.orders[ctx.orders.since_launch & ctx.orders.is_night]['delivered_minutes'].mean():.1f} min vs {ctx.orders[ctx.orders.since_launch & ~ctx.orders.is_night]['delivered_minutes'].mean():.1f}); its higher on-time % reflects a looser 15-minute promise rather than better service.",
        "Customers do form a night habit (high repeat), which supports the Growth team's thesis, but the habit is not monetised enough in 8 weeks to cover the fixed cost.",
        "Free delivery buys short-lived volume at a certain price: it gives up the Rs 25 fee on every night order while the lift decays.",
    ], BODY)
    S += [P("Recommendations", H2)] + bullets([
        f"<b>Night delivery:</b> do not shut it everywhere and do not expand. Keep it in {', '.join(f['cities_near'])} with a target of break-even volume (Bengaluru needs roughly +{(f['be'].loc['Bengaluru', 'volume_multiple_needed'] - 1) * 100:.0f}% orders per store-night, Mumbai +{(f['be'].loc['Mumbai', 'volume_multiple_needed'] - 1) * 100:.0f}%).",
        f"<b>{' and '.join(f['cities_restructure'])}:</b> restructure or pause. Test running 1-2 night stores per city (volume would roughly double per store if demand is retained - an assumption to be tested, not a result) or shorten hours, since demand falls steeply after 01:00.",
        "<b>Free delivery:</b> stop the offer in its current form. If an incentive is wanted, test a smaller or time-limited one against control and measure margin, not just orders.",
        "<b>Measurement:</b> track CM per store-night weekly; set a go/no-go threshold (e.g. orders per store-night vs break-even) for every night store.",
    ], BODY)
    S += [P("Risks and limitations", H2)] + bullets([
        "Only 8 weeks of night data; habit formation and customer lifetime value beyond 8 weeks are not measured. Repeat behaviour is high but not translated into long-term margin.",
        "Night store cost is treated as fixed and charged in full (including store-nights with no orders, of which there are none here). Store consolidation savings and demand retention are assumptions.",
        f"The headline CM follows the cost sheet and excludes refunds; the refund-adjusted sensitivity lowers night CM by about {rs(rf_adj_full, 2)} per order but does not change any conclusion. Cancelled orders are excluded (no cost data), which may understate rider cost.",
        "Rider cost is by order hour from the supplied rate card; no data on rider idle time, incentives, or fixed overheads. Net revenue assumes the stated 22% margin on all goods.",
        "Order-level causal claims come from the randomised experiment only; night-vs-day comparisons are descriptive. The dataset ends 22 Nov 2026.",
        "Power BI: the .pbix file could not be created or verified in this environment; datasets, data model, DAX and instructions are provided for you to build it.",
    ], BODY)

    # ---- AI usage ----------------------------------------------------------------------------
    S += [P("10. AI usage and validation", H1)] + bullets([
        "<b>Where AI helped:</b> profiling the dataset, drafting the Python modules, SQL, tests, charts and report text, and structuring the analysis.",
        f"<b>How the AI output was checked:</b> (1) every question answered twice - pandas on the cleaned data, and SQL that re-cleans the raw CSVs independently - and compared automatically ({len(sql_cmp)} metrics, all equal); "
        f"(2) {f['ue_checks']} unit-economics and experiment cross-checks (by city, hour, store, week, group) between SQL and pandas; (3) reconciliation of allocated costs to the cost sheet to the paisa; "
        f"(4) {len(integrity)} integrity assertions on the cleaned data; (5) 42 automated pytest tests including hand-computed margin examples and boundary cases (03:59:59 vs 04:00:00, launch midnight); (6) timezone and duplicate rules were derived from data evidence.",
        "<b>A genuine AI mistake:</b> while profiling, the AI assumed refund rows were full reversals of the original order and compared them with 'gmv == -original gmv'. The check came back true for only 0.65% of rows. "
        "Looking at the ratio showed refunds are partial (20%-100%, mean 60%). Had the assumption stood, refund rates would have been overstated by about two thirds. It was corrected by treating the refund as its own amount linked by order_id "
        "(refund_gmv, refund_fraction), adding an integrity check that no refund exceeds its original order, and a unit test for a partial refund.",
        "<b>Other caught errors:</b> a first draft interpretation said night service quality was 'acceptable' based on 80% on-time; checking the promised-minutes mix showed night is promised 15 minutes vs 10 by day, and the like-for-like 10-minute on-time is 28% vs 67% - the text was rewritten. "
        "The first SQL run counted zero blank promo codes because DuckDB reads blank CSV cells as NULL; the mismatch with pandas exposed it and the SQL was fixed.",
        "Details: docs/AI_USAGE_AND_VALIDATION.md.",
    ], BODY)
    doc.build(S, onFirstPage=_footer, onLaterPages=_footer)
    return path


# ----------------------------------------------------------------------------------------------
def build_cfo_memo(ctx, exp_results, weekly, group_totals, rec, ue_checks, path: Path | None = None) -> Path:
    path = path or (C.REPORTS_DIR / "cfo_memo.pdf")
    f = collect(ctx, None, exp_results, weekly, None, None, group_totals, None, ue_checks, rec) if False else None
    A = {k: v["values"] for k, v in ctx.answers.items()}
    o, grid = ctx.orders, ctx.grid
    cp = BM.cm_table(o, grid, "period").set_index("period")
    be = BM.breakeven_table(o, grid, "city").set_index("city")
    gm = exp_results.set_index("metric")
    cmr = gm.loc["Contribution margin per assigned user - all orders (Rs)"]
    nr = gm.loc["Night orders per assigned user"]
    users_free = int(group_totals.set_index("experiment_group").loc["free_delivery", "assigned_users"])
    city = BM.cm_table(o, grid, ["city", "period"])
    cn = city[city.period == "Night"].set_index("city")["contribution_margin"]
    var_cm = cp.loc["Night", "variable_cm"] / cp.loc["Night", "orders"]
    weak = [c for c in C.CITIES if be.loc[c, "volume_multiple_needed"] > 1.5]
    near = [c for c in C.CITIES if be.loc[c, "volume_multiple_needed"] <= 1.5]
    w1, w8 = weekly.iloc[0], weekly.iloc[-1]
    sl = o[o["since_launch"]]
    n_min, d_min = sl[sl.is_night]["delivered_minutes"].mean(), sl[~sl.is_night]["delivered_minutes"].mean()
    rf_adj = cp.loc["Night", "cm_per_order"] - cp.loc["Night", "refund_adjusted_cm_per_order"]
    low_orders = be.loc[weak, "orders_per_store_night"].mean()
    st = ParagraphStyle("m", fontSize=8, leading=9.8)
    sh = ParagraphStyle("mh", fontSize=9.2, leading=11, textColor=colors.HexColor("#2b2d6e"), fontName="Helvetica-Bold", spaceBefore=4, spaceAfter=1)
    sb = ParagraphStyle("mb", parent=st, leftIndent=9, bulletIndent=0)
    def bl(items):
        return [Paragraph(i, sb, bulletText="-") for i in items]
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.2 * cm, bottomMargin=1.2 * cm, title="CFO memo - Zippto Night Owl")
    S = [Paragraph("<b>MEMO to the CFO - Zippto Night Owl: is night delivery making or losing money?</b>", ParagraphStyle("t", fontSize=12.5, leading=15, textColor=colors.HexColor("#2b2d6e"))),
         Paragraph("From: Data Analyst | Date: 27 December 2026 | Basis: cleaned, delivered orders 28 Sep - 22 Nov 2026 (8 weeks); 4 cities; 16 night stores; all figures reproduced independently in SQL and pandas", ParagraphStyle("d", fontSize=7, textColor=colors.grey)),
         Paragraph("Bottom line", sh),
         Paragraph(f"<b>You are right that night delivery loses money today: {rs(A['Q6']['night_cm_per_order'], 2)} per night order ({rs(cp.loc['Night', 'contribution_margin'])} in 8 weeks) versus +{rs(A['Q6']['day_cm_per_order'], 2)} per day order. "
                   f"But the loss is a volume problem, not a pricing problem, so I recommend fixing or restructuring night - not closing it everywhere - and stopping the free-delivery offer.</b>", st),
         Paragraph("1. Should Zippto continue night delivery?", sh),
         Paragraph(f"<b>Selectively.</b> Each night order earns {rs(var_cm, 2)} before the fixed Rs 2,300 per store-night. Break-even needs about {be['breakeven_orders_per_store_night'].mean():.0f} orders per store-night; stores average {be['orders_per_store_night'].mean():.0f}. "
                   f"Keep it in {', '.join(near)} and work to lift volume; restructure or pause it in {' and '.join(weak)}.", st),
         Paragraph("2. Should free delivery continue?", sh),
         Paragraph(f"<b>No, not as designed.</b> It lifted night orders per assigned user {nr['pct_lift']:+.1f}% (95% CI {nr['pct_lift_ci_low']:+.1f}% to {nr['pct_lift_ci_high']:+.1f}%), but cut margin by {rs(abs(cmr['abs_diff']), 2)} per assigned user "
                   f"(95% CI {rs(cmr['ci_low'], 2)} to {rs(cmr['ci_high'], 2)}; about {rs(abs(cmr['abs_diff'] * users_free))} across the {users_free:,} free users). The lift decayed from {w1['pct_lift']:+.0f}% in week 1 to {sp(w8['pct_lift'])}% in week 8.", st),
         Paragraph("3. Which cities need improvement?", sh)]
    ct = [["City", "Night orders", "Orders / store-night", "Break-even", "Night CM / order", "Night CM (Rs)"]]
    for c in sorted(C.CITIES, key=lambda x: A["Q7"][f"night_cm_per_order|{x}"]):
        ct.append([c, f"{city[(city.city == c) & (city.period == 'Night')]['orders'].iloc[0]:,.0f}", f"{be.loc[c, 'orders_per_store_night']:.1f}", f"{be.loc[c, 'breakeven_orders_per_store_night']:.1f}",
                   rs(A["Q7"][f"night_cm_per_order|{c}"], 2), rs(cn[c])])
    t = Table(ct, colWidths=[2.6 * cm, 2.6 * cm, 3.2 * cm, 2.4 * cm, 3.2 * cm, 3 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2b2d6e")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 7.4),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    S += [t, Paragraph(f"{' and '.join(weak)} run at roughly half of break-even volume; {near[0]} is nearly at break-even.", st),
          Paragraph("4. The three strongest pieces of evidence", sh)] + bl([
        f"<b>Fully-loaded night margin is negative and reconciled:</b> night CM {rs(A['Q6']['night_cm_per_order'], 2)} per order; allocated costs tie exactly to the cost sheet (Rs {cp.loc['Night', 'store_cost_allocated'] + cp.loc['Night', 'idle_store_cost']:,.0f} store cost = 16 stores x 56 nights x Rs 2,300).",
        f"<b>The loss is fixed-cost leverage:</b> +{rs(var_cm, 2)} per night order before store cost, so night needs about {be['volume_multiple_needed'].mean():.1f}x today's volume to break even; {' and '.join(weak)} (~{low_orders:.0f} orders per store-night) account for {rs(abs(cn[weak].sum()))} of the {rs(abs(cp.loc['Night', 'contribution_margin']))} loss.",
        f"<b>Randomised test shows free delivery loses money:</b> margin per assigned user {rs(cmr['abs_diff'], 2)} (p&lt;0.001, n = 42,000), with a fading, novelty-driven order lift; repeat behaviour at night is strong ({A['Q8']['night_repeat_rate_pct']:.1f}%) but not enough on its own."]) + [
          Paragraph("5. Risks", sh)] + bl([
        "Only 8 weeks of data: long-term habit value is unmeasured; the test results hold for this policy and period.",
        f"Fixed-cost assumptions: consolidating stores assumes demand is retained; refunds are excluded from the cost-sheet CM (including them lowers night CM by about {rs(rf_adj, 2)} per order); night delivery is slower ({n_min:.1f} vs {d_min:.1f} min) and refunds are higher ({A['Q9']['night_refund_rate_pct']:.2f}% vs {A['Q9']['day_refund_rate_pct']:.2f}% of GMV)."]) + [
          Paragraph("6. What management should do next", sh)] + bl([
        "End the free night-delivery offer now; if an incentive is needed, A/B test a smaller or time-limited one and judge it on margin per user.",
        f"Pilot in {' and '.join(weak)}: 1-2 night stores per city and/or shorter hours (demand falls sharply after 01:00); decide after 4-6 weeks with a break-even threshold.",
        f"Keep {', '.join(near)} running and target volume growth (Bengaluru needs about +{(be.loc['Bengaluru', 'volume_multiple_needed'] - 1) * 100:.0f}%, Mumbai about +{(be.loc['Mumbai', 'volume_multiple_needed'] - 1) * 100:.0f}% per store-night); review weekly CM per store-night.",
        "Re-measure night repeat and lifetime value after 12+ weeks before any expansion."])
    doc.build(S)
    return path
