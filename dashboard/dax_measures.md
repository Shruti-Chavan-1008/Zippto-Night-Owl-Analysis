# DAX measures

Create a measure table `_Measures` (Enter data -> blank) and add the measures below. **Not executed in Power BI Desktop here**: compare each result on an unfiltered report with `dashboard_data/expected_kpis.csv` (e.g. [Delivered Orders] = 316,981; [Night CM per Order] = -21.52).

## Core
```DAX
Delivered Orders = COUNTROWS ( fact_orders )
GMV = SUM ( fact_orders[gmv] )
Discounts = SUM ( fact_orders[discount] )
Refund GMV = SUM ( fact_orders[refund_gmv] )
Net GMV = [GMV] - [Refund GMV]
AOV = DIVIDE ( [GMV], [Delivered Orders] )
Delivery Fee Revenue = SUM ( fact_orders[delivery_fee] )
Net Revenue = SUM ( fact_orders[net_revenue] )          -- 22% x (GMV - discount) + delivery fee
Rider Cost = SUM ( fact_orders[rider_cost] )
Packaging Cost = SUM ( fact_orders[packaging_cost] )
Store Cost Allocated = SUM ( fact_orders[store_cost_allocated] )
```

## Idle store-night cost (store-nights with zero orders) - only when a night hour is in scope
```DAX
Idle Store Cost =
VAR NightInScope = COUNTROWS ( FILTER ( dim_hour, dim_hour[is_night] = 1 ) ) > 0
VAR NoGroupFilter = NOT ISFILTERED ( dim_experiment_group[experiment_group] )
RETURN IF ( NightInScope && NoGroupFilter, SUM ( fact_store_night[idle_store_cost] ), 0 )

Store Cost Total = [Store Cost Allocated] + [Idle Store Cost]

Contribution Margin = [Net Revenue] - [Rider Cost] - [Packaging Cost] - [Store Cost Total]
Variable CM = SUM ( fact_orders[variable_cm] )                      -- before the fixed store cost
CM per Order = DIVIDE ( [Contribution Margin], [Delivered Orders] )
Refund-adjusted CM = [Contribution Margin] - 0.22 * SUM ( fact_orders[refund_gmv] )
```
(In this dataset idle cost is Rs 0, so [Contribution Margin] ties to the Python/SQL numbers either way.)

## Night vs day (since launch)
```DAX
Orders Since Launch = CALCULATE ( [Delivered Orders], fact_orders[since_launch] = 1 )
Night Orders = CALCULATE ( [Delivered Orders], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Day Orders = CALCULATE ( [Delivered Orders], dim_hour[is_night] = 0, fact_orders[since_launch] = 1 )
Night Order Share % = DIVIDE ( [Night Orders], [Orders Since Launch] ) * 100
Night AOV = CALCULATE ( [AOV], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Day AOV = CALCULATE ( [AOV], dim_hour[is_night] = 0, fact_orders[since_launch] = 1 )
Night CM = CALCULATE ( [Contribution Margin], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Day CM = CALCULATE ( [Contribution Margin], dim_hour[is_night] = 0, fact_orders[since_launch] = 1 )
Night CM per Order = DIVIDE ( [Night CM], [Night Orders] )
Day CM per Order = DIVIDE ( [Day CM], [Day Orders] )
Night On-Time % = CALCULATE ( DIVIDE ( SUM ( fact_orders[on_time] ), [Delivered Orders] ), dim_hour[is_night] = 1, fact_orders[since_launch] = 1 ) * 100
Day On-Time % = CALCULATE ( DIVIDE ( SUM ( fact_orders[on_time] ), [Delivered Orders] ), dim_hour[is_night] = 0, fact_orders[since_launch] = 1 ) * 100
```

## Page 2 - Night economics
```DAX
Night Rider Cost = CALCULATE ( [Rider Cost], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Night Packaging Cost = CALCULATE ( [Packaging Cost], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Night Store Cost = CALCULATE ( [Store Cost Total], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Night Variable CM per Order = DIVIDE ( CALCULATE ( [Variable CM], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 ), [Night Orders] )
Store Nights = CALCULATE ( COUNTROWS ( fact_store_night ) )
Orders per Store-Night = DIVIDE ( [Night Orders], [Store Nights] )
Break-even Orders per Store-Night = DIVIDE ( 2300, [Night Variable CM per Order] )
Volume Multiple Needed = DIVIDE ( [Break-even Orders per Store-Night], [Orders per Store-Night] )
```
Visuals: clustered bar `dim_city[city]` x [Night CM per Order]; column chart `dim_hour[hour_band]` x [CM per Order]; stacked column of [Night Rider Cost], [Night Packaging Cost], [Night Store Cost]; table by `dim_store[store_id]`.
(The Rs 2,300 constant matches cost_sheet.json; store it as a What-if parameter if you prefer.)

## Page 3 - Customer behaviour
```DAX
Night Order Count (customer) = CALCULATE ( COUNTROWS ( fact_orders ), dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Night Customers = CALCULATE ( DISTINCTCOUNT ( fact_orders[customer_id] ), dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Night Repeaters =
CALCULATE (
    COUNTROWS ( FILTER ( VALUES ( fact_orders[customer_id] ), [Night Order Count (customer)] >= 2 ) ),
    dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Night Repeat Rate % = DIVIDE ( [Night Repeaters], [Night Customers] ) * 100
Order Frequency = DIVIDE ( [Delivered Orders], DISTINCTCOUNT ( fact_orders[customer_id] ) )
Refund Rate % = DIVIDE ( [Refund GMV], [GMV] ) * 100
Night Refund Rate % = CALCULATE ( [Refund Rate %], dim_hour[is_night] = 1, fact_orders[since_launch] = 1 )
Day Refund Rate % = CALCULATE ( [Refund Rate %], dim_hour[is_night] = 0, fact_orders[since_launch] = 1 )
```
Weekly trends: line charts with `dim_week[week_label]` on the axis and [Delivered Orders], [AOV], [Refund Rate %], [CM per Order].

## Page 4 - Experiment
```DAX
Assigned Users = COUNTROWS ( fact_experiment_users )
Users with Order = SUM ( fact_experiment_users[converted] )
Conversion Rate % = DIVIDE ( [Users with Order], [Assigned Users] ) * 100
Night Orders (users) = SUM ( fact_experiment_users[night_orders] )
Night Orders per Assigned User = DIVIDE ( [Night Orders (users)], [Assigned Users] )
Orders per Assigned User = DIVIDE ( SUM ( fact_experiment_users[orders_since_launch] ), [Assigned Users] )
CM per Assigned User = DIVIDE ( SUM ( fact_experiment_users[cm_since_launch] ), [Assigned Users] )
Group CM = SUM ( fact_experiment_users[cm_since_launch] )
Night Orders Lift % =
VAR F = CALCULATE ( [Night Orders per Assigned User], dim_experiment_group[experiment_group] = "free_delivery" )
VAR C = CALCULATE ( [Night Orders per Assigned User], dim_experiment_group[experiment_group] = "control" )
RETURN DIVIDE ( F, C ) - 1
CM per User Difference =
CALCULATE ( [CM per Assigned User], dim_experiment_group[experiment_group] = "free_delivery" )
 - CALCULATE ( [CM per Assigned User], dim_experiment_group[experiment_group] = "control" )

-- weekly (fact_experiment_week_city): assigned_users is repeated for each week, so this is weekly orders per user
Weekly Night Orders per User = DIVIDE ( SUM ( fact_experiment_week_city[night_orders] ), SUM ( fact_experiment_week_city[assigned_users] ) )
Weekly Night CM per User = DIVIDE ( SUM ( fact_experiment_week_city[night_cm] ), SUM ( fact_experiment_week_city[assigned_users] ) )
```
Visuals: cards for the lift and CM difference; clustered columns of [Conversion Rate %], [Orders per Assigned User], [CM per Assigned User] by group; line chart `dim_week[week_label]` x [Weekly Night Orders per User] with `experiment_group` as legend (shows the novelty decay).
Statistical tests/CIs are not recomputed in DAX; show them from `summary_experiment_results.csv` in a table visual.
