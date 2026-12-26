# Interview questions and model answers (with this project's real numbers)

## Data cleaning
**Q. What data problems did you find and how did you handle each?**
Duplicate order rows (3,702), two timestamp conventions (102,224 UTC rows), 13 spellings of 4 cities, 917 test orders, refunds as negative `-R` rows (10,005 after de-dup), cancelled orders (8,661), blank promo codes (meaning "no promo"). Each fix is logged with rows affected/corrected/removed/remaining in `reports/data_quality_report.csv`. Raw files are untouched.

**Q. Why did you not drop rows that look the same?**
Because duplicates are defined by the business key `order_id`, validated by proving duplicate groups have identical content. Look-alike rows with different order_ids (same customer/store/time/GMV) - there were none, but repeat purchases would have been kept.

**Q. UTC and IST: how did you know which rows were UTC?**
Rows from `legacy_pos` end in `Z`. I did not assume: 1,547 orders were logged in both systems and in every case the legacy clock was exactly 330 minutes behind the app clock - so legacy = UTC, app = IST. Conversion is +5:30 for legacy rows only, and the original text column is kept.

**Q. What goes wrong if you treat UTC rows as IST?**
An order at 01:00 IST appears as 19:30 the previous evening, so night orders fall into the day bucket and weeks/dates shift; the hourly demand curve is distorted and rider cost by hour is wrong.

**Q. How did you handle refunds?**
Refund rows are not orders. `O123-R` links to `O123`; refund amount = -gmv; refunds are partial (20%-100%, mean 60%) and stamped 6 hours after the order. I attribute each refund to the original order's night/day, week and city; using the refund row's own timestamp would create 1,461 phantom pre-launch "night orders".

**Q. Why remove duplicates before test orders?**
So the Q10 count is a pure duplicate count (3,702). If tests were removed first it would be 3,685 (17 duplicated rows are test rows); I state both.

## SQL
**Q. How did you validate your answers?** A second implementation in SQL (DuckDB) that re-cleans the raw CSVs (`sql/00_clean_views.sql`) - no shared code. 40/40 answer metrics and 70 more cross-checks match.
**Q. Show a window-function use.** `row_number() OVER (PARTITION BY order_id ORDER BY app-first)` for de-duplication; `rank() OVER (ORDER BY net_gmv DESC)` in Q2.
**Q. How do you get store-nights with no orders in SQL?** `CROSS JOIN` night-enabled stores with `generate_series` of dates, then `LEFT JOIN` the order counts and `COALESCE(n,0)`.
**Q. FILTER clause?** `avg(gmv) FILTER (WHERE is_night)` computes conditional aggregates in one pass.

## Contribution margin
**Q. Define contribution margin.** Net revenue (22% x (GMV - discount) + delivery fee) minus rider cost by order hour, minus Rs 7 packaging, minus night store cost. Night -Rs 21.52/order, day +Rs 97.17.
**Q. Why is night negative if each order is positive?** Each night order earns +Rs 48.71 before the fixed Rs 2,300 per store-night; a store averages ~33 orders and needs ~47 to break even.
**Q. How did you treat store-nights with zero orders?** The grid has every night-enabled store x every night (896). Idle cost is kept as its own line in all totals. None had zero orders here (minimum 10) - a unit test proves the logic with synthetic data.
**Q. Why allocate store cost per order at all?** To show CM by hour/store/week and per order; totals are anchored to the cost sheet (allocated + idle = 16 x 56 x 2,300).
**Q. Did you double-count refunds/discounts/fees?** No: the discount reduces the goods base once; delivery fee added once; refunds are reported separately (net GMV) and not subtracted again in net revenue. A refund-adjusted CM sensitivity (-Rs 24.36 night) is shown.
**Q. Which city is worst and why?** Hyderabad (-Rs 52.14) and Gurugram (-Rs 50.65) get ~23 orders per store-night vs break-even ~47; Bengaluru gets ~45 (-Rs 1.77).

## Experiment
**Q. Why randomisation checks?** To confirm the comparison is fair: group sizes (21,098 vs 20,902, binomial p = 0.34), city balance (p = 0.49), pre-launch orders/spend balanced, no duplicates/missing assignments, and compliance (free group paid Rs 0).
**Q. Why keep users with zero orders?** Intention-to-treat: the treatment may change who orders at all; dropping non-orderers would bias per-user metrics.
**Q. Which test for which outcome?** Binary -> two-proportion z-test/Newcombe CI; counts -> Welch/Poisson with robust SE; AOV -> OLS clustered by customer; margin per user -> Welch + bootstrap (skewed).
**Q. How did you handle repeated orders from the same customer?** User-level aggregation for per-user metrics and customer-clustered standard errors for order-level AOV; bootstrap resamples users.
**Q. Interpret the 95% CI.** For night orders per user the lift is +14.9% (CI +10.1% to +19.7%): if the experiment were repeated many times, 95% of such intervals would cover the true lift. It is not "95% probability the effect is in the interval".
**Q. Statistical vs practical significance?** The tenure imbalance (3 days) is statistically detectable (p = 0.009) but practically negligible (SMD -0.03). Conversely the order lift is significant, yet margin per user falls - significance of orders does not mean profit.
**Q. What is a novelty effect and what is the evidence?** A temporary lift due to newness. Weekly lift falls from +36.6% (week 9) to about 0% (week 16); the group-by-week interaction is 0.964 per week (p < 0.001).
**Q. What can you not conclude?** Effects beyond 8 weeks, in other cities, or for other discount levels; long-term habit value.
**Q. Why report variable CM per user as well?** Store cost is fixed whichever group orders, so margin before store cost is the cleaner incremental measure; it is also lower under free delivery (-Rs 7.47 per user).

## CFO recommendations
**Q. Should Zippto continue night delivery?** Selectively: keep and grow Bengaluru and Mumbai; restructure or pause Gurugram and Hyderabad (pilot 1-2 night stores/shorter hours).
**Q. Should free delivery continue?** No - margin per assigned user -Rs 14.16 (CI -20.44 to -7.85), lift fading.
**Q. Three strongest pieces of evidence?** (1) negative fully loaded night CM that reconciles to the cost sheet; (2) the loss is fixed-cost/volume (+Rs 48.71 variable CM, ~33 vs ~47 orders per store-night); (3) the randomised test: more orders but lower margin and fading lift.
**Q. Biggest risks?** 8 weeks only; consolidation assumes demand retention; refunds excluded from headline CM; cancelled orders' costs unknown; night service is slower (12.5 vs 9.1 min).
**Q. The on-time % is higher at night - is service better?** No: the promise is 15 minutes vs 10; like-for-like 10-minute on-time is 28.4% vs 66.6%.
