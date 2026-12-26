# Accounting definitions and allocation assumptions

| Term | Definition |
|------|-----------|
| Delivered order | status DELIVERED, one row per `order_id`, not a test order. Refund (`-R`) and cancelled rows are never delivered orders. |
| Night / Day | Night = IST 00:00 <= time < 04:00. Day = everything else. Evaluated on the **IST** time of the order. |
| Since launch | created_at (IST) >= 2026-09-28 00:00. Week 1 starts Mon 2026-08-03, so launch is the start of week 9. |
| GMV | `gmv` of delivered orders (before discount, before refunds). |
| Discount | `discount` column (promo codes SAVE15 and NIGHT15). Reduces the goods base for margin. |
| Refund GMV | Partial refund amount (positive) from the linked `-R` row (`-gmv`). Attributed to the original order's night/day, week, city, store. |
| Net GMV | GMV - refund GMV (Q2). |
| Goods margin | 22% x (GMV - discount)  (`gross_margin_on_goods` in cost_sheet.json) |
| Delivery fee | `delivery_fee` (Rs 25 night control, Rs 0 night free-delivery group, Rs 15 day) |
| Net revenue | goods margin + delivery fee (the cost sheet's definition). Refunds are **not** deducted here, so they are never double counted. |
| Rider cost | `cost_rider_by_hour.csv` rate for the IST hour of the order: Rs 58 (00-04), Rs 42 (04-06, 22-24), Rs 34 (06-22). |
| Packaging | Rs 7 per delivered order. |
| Night store cost | Rs 2,300 per night-enabled store per night. 16 stores x 56 nights (28 Sep - 22 Nov) = 896 store-nights = Rs 2,060,800. |
| Contribution margin (CM) | net revenue - rider - packaging - night store cost. |
| Variable CM | net revenue - rider - packaging (before the fixed store cost). |
| Refund-adjusted CM | CM - 22% x refund GMV (sensitivity: reverses the goods margin on refunded GMV; not the headline). |

## Store-night allocation
* A store-night is (night-enabled store, IST date). Its cost Rs 2,300 is split equally across that store-night's delivered night orders: cost per order = 2,300 / n.
* **Zero-order store-nights:** cannot be split, so the cost is carried as `idle_store_cost` and included in every group total (night, city, store, week) and in cost per order. For groupings that cannot hold it (hour band) an explicit "Idle store-nights (no orders)" row is added. In this data no store-night had fewer than 10 orders, so idle cost = Rs 0 - the logic is proven by unit tests with synthetic data.
* Night orders at non-night-enabled stores would carry no store cost; there are none among delivered orders.
* Day orders carry no store cost. Pre-launch there is no night operation.
* **Reconciliation:** allocated + idle store cost = 16 x 56 x 2,300 exactly; rider and packaging totals re-derived independently from the cost files; net revenue re-derived from its formula (`outputs/analysis_results/cost_reconciliation.csv`).

## Why refunds are not in the headline CM
The cost sheet defines net revenue without a refund term, and questions.md asks for "net revenue after discounts". Subtracting refunds again would double count. The report shows the refund-adjusted CM as a sensitivity (night -Rs 24.36 vs -Rs 21.52 per order); conclusions are unchanged.

## Experiment margin metrics
CM per assigned user = sum of CM of that user's delivered orders since launch / users (zero-order users count as 0). Because store cost is fixed regardless of group, **variable CM per user** is the cleaner incremental metric; both are reported and both are lower under free delivery.
