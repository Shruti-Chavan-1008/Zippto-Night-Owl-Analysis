# AI usage and validation log

## Where AI helped
Dataset profiling, designing the cleaning rules, writing the Python modules / SQL / tests / charts / PDF generator, and drafting explanations. Every business number comes from running code on the dataset - none was typed in by hand.

## How AI-generated code was checked
1. **Two independent implementations.** pandas answers come from `src/`; SQL answers come from `sql/00_clean_views.sql`, which re-cleans the raw CSVs itself (it imports nothing from Python). `validation.compare_answers` checks all 40 metrics of the 12 answers; `compare_unit_econ` checks 70 more (CM by city/hour/store/week, experiment group totals).
2. **Reconciliation** of allocated costs back to the cost sheet.
3. **Integrity assertions** (18) on cleaned data: unique ids, no test/refund rows among delivered, no night orders before launch, etc.
4. **42 pytest tests**, including hand-calculated margin examples, 03:59:59 / 04:00:00 and launch-midnight boundaries, UTC conversion across midnight, partial-refund linking, zero-order store-nights, test-vs-SciPy comparison of statistics, and a test that proves the comparison function can detect a mismatch.
5. **Evidence-based rules:** UTC/IST proved by 1,547 cross-system duplicate pairs (all exactly 330 minutes apart); `order_id` proved as the duplicate key (0 conflicting groups, 0 look-alikes).

## One genuine mistake made by the AI (and how it was caught)
**The mistake:** while profiling `orders.csv` the AI assumed each refund row (`-R`, negative GMV) reverses the *whole* original order, i.e. `refund gmv == -original gmv`.
**Detection:** the AI's own verification line computed the share of refunds whose amount equals the negative original GMV: **0.65%**. Looking at the ratio refund/original showed it ranges from 20% to 100% in steps of 20% (mean 60%).
**Impact if uncorrected:** refund amounts and the refund rate would have been overstated by roughly two thirds.
**Correction:** refunds are modelled as partial amounts linked by `original_order_id` (`refund_gmv`, `refund_fraction`); an integrity check asserts no refund exceeds its original order; a unit test covers a 60% refund; the report states refunds are partial.

## Other errors caught during the build (also real)
* A first draft of the Q5 interpretation said night service quality was "acceptable" because 80% of night orders were on time. Checking the promised-minutes mix showed night orders are promised 15 minutes and day orders 10; on a like-for-like 10-minute standard night is 28.4% vs 66.6% and mean delivery time is 12.5 vs 9.1 minutes. The interpretation was rewritten.
* The first SQL run reported zero blank promo codes because DuckDB reads blank CSV cells as NULL (the SQL tested `= ''`). The mismatch against pandas exposed it; the SQL now handles NULL.
* A test fixture for the mismatch detector did not provide the Q2/Q7 table shapes the comparer expects; the test was fixed.
* Relative lift is not defined when the control mean is negative (night CM per user); the first output showed a meaningless +354%. It is now reported as n/a with the absolute Rs difference.
