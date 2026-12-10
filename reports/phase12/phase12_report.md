# Phase 12: Alerting and scenario simulation

Alerts and scenarios are computed by fixed rules and solvers; no LLM is involved. Customer demand, delivery outcomes and shipment predictions come from the real DataCo orders. Suppliers, purchase orders, inventory, warehouses, lanes, prices and capacities are SYNTHETIC (Phase 3). Dates are 2017-2018 because the data ends on 2018-01-31.

## 1. Alerts at 2018-01-29

28 unresolved alerts (3 critical). 32 alert rows exist after 4 runs; 4 were closed automatically.

| alert_type | critical | high | medium | total |
| --- | --- | --- | --- | --- |
| demand_spike | 1 | 0 | 0 | 1 |
| shipment_delay | 0 | 0 | 5 | 5 |
| stockout_risk | 1 | 1 | 3 | 5 |
| supplier_concentration | 1 | 3 | 10 | 14 |
| supplier_deterioration | 0 | 1 | 1 | 2 |
| warehouse_capacity | 0 | 0 | 1 | 1 |

Top 10 by priority (10 x severity rank + log10 of the money at risk):

| priority | severity | title | recommended_action |
| --- | --- | --- | --- |
| 46.000 | critical | S-128 is the only source of 2 products worth 999,373 in yearly sales | Qualify a second supplier for S-128's sole-sourced products, starting with Diamondback Women's Serene Classic Comfort Bi. |
| 44.040 | critical | Demand for Fighting video games jumped to 294 units in the week of 2018-01-15 (16.2x normal) | Check stock cover for Fighting video games at the warehouses that serve it and confirm the spike with sales before reordering. |
| 43.570 | critical | Fighting video games at WH-BOM has a 64% chance of running out before new stock arrives | Reorder Fighting video games for WH-BOM now (inventory position 0 vs reorder point 520). |
| 35.470 | high | S-115 is the only source of 1 product worth 296,926 in yearly sales | Qualify a second supplier for S-115's sole-sourced products, starting with Under Armour Girls' Toddler Spine Surge Runni. |
| 35.160 | high | Supplier S-102 is deteriorating (risk score up 20.8 points in 3 months) | Review S-102's open orders and qualify or shift volume to an alternative supplier. |
| 35.010 | high | S-135 is the only source of 1 product worth 103,428 in yearly sales | Qualify a second supplier for S-135's sole-sourced products, starting with Industrial consumer electronics. |
| 35.010 | high | S-137 is the only source of 1 product worth 101,392 in yearly sales | Qualify a second supplier for S-137's sole-sourced products, starting with First aid kit. |
| 33.340 | high | DVDs at WH-SYD has a 41% chance of running out before new stock arrives | Reorder DVDs for WH-SYD now (inventory position 18 vs reorder point 104). A transfer of 87 units from DC-SIN (21 days) is faster than the supplier. |
| 26.220 | medium | WH-SHA will be 81% full once open orders arrive | Delay or redirect inbound orders for WH-SHA, or move slow stock to a warehouse with room. |
| 25.780 | medium | Supplier S-112 is deteriorating (risk score up 14.2 points in 3 months) | Review S-112's open orders and qualify or shift volume to an alternative supplier. |

## 2. Deduplication across weekly runs

The same unresolved condition updates its alert instead of creating a new one. An alert closes itself after 2 consecutive runs without its condition. Across the runs below the rules fired 87 times and produced 32 alert rows.

| as_of_date | fired | created | updated | unchanged | auto_resolved | missed (kept open) |
| --- | --- | --- | --- | --- | --- | --- |
| 2018-01-08 | 18 | 18 | 0 | 0 | 0 | 0 |
| 2018-01-15 | 24 | 6 | 18 | 0 | 0 | 0 |
| 2018-01-22 | 19 | 2 | 17 | 0 | 0 | 7 |
| 2018-01-29 | 26 | 6 | 20 | 0 | 4 | 2 |

## 3. Did the shipment-delay alerts come true?

Shipments behind a shipment-delay alert at each date, and whether they were in fact delivered late (known only afterwards, so this is a check, not an input).

| as_of | in_flight | in_flight_late_rate | alerted_shipments | alerted_late_rate | not_alerted_late_rate |
| --- | --- | --- | --- | --- | --- |
| 2018-01-08 | 220 | 0.668 | 27 | 1.000 | 0.622 |
| 2018-01-15 | 222 | 0.694 | 65 | 0.985 | 0.573 |
| 2018-01-22 | 245 | 0.706 | 18 | 1.000 | 0.683 |
| 2018-01-29 | 238 | 0.698 | 46 | 0.870 | 0.656 |

Pooled: 95.5% of alerted shipments were late against 69.2% of all in-flight shipments. Most of the signal is the DataCo shipping-mode pattern (First and Second Class are almost always late, data limitation L1), so the alerts are right but say little the mode does not already say.

## 4. Rules that raised nothing

- Route disruption: 23 lanes had enough recent deliveries to test. The strongest change was DC-SIN to Southeast Asia by CR-CONTI (Standard Class): 46.1% late in the last 28 days vs 38.8% before, q = 0.658 (threshold 0.05). Lane lateness does not move on its own here because carriers are a synthetic link on real orders.
- Demand spike: in the week of 2018-01-22 the largest rise was Fighting video games at 291 units, 6.82x the mean but z = 2.69 (threshold 3.0). One spike fired a week earlier and is still open (section 2).
- Warehouse capacity raised one medium alert; the fullest site is near 81% of capacity (threshold 80%).

## 5. What-if scenarios

Each scenario shows three columns: **baseline** (the optimised plan under normal conditions), **plan unchanged** (the same plan with the shock and no reaction) and **re-optimised** (the solver re-run with the shock, checked by the Phase 9 verifier). Procurement and routing cover Jul-Sep 2017; inventory is the live position at 2018-01-29 and is not re-planned. Lead times and days per unit are averages over the units still delivered, so they can fall when slow supply is lost. Rates are shares (1.0000 = 100%).

### Largest supplier unavailable

Shock: [{"type": "supplier_unavailable", "supplier": "S-115", "supplier_id": 15}]. Re-optimised plans verified; 14.07 s; stored as scenario 55.

| group | kpi | baseline | plan unchanged | reoptimised |
| --- | --- | --- | --- | --- |
| cost | Procurement cost incl. lost sales | 2,540,974.92 | 2,759,515.65 | 2,683,232.88 |
| cost | Routing cost incl. lost sales | 1,987,607.48 | 2,165,642.17 | 2,094,571.22 |
| delivery_time | Average supply lead time (days) | 33.15 | 30.60 | 30.94 |
| delivery_time | Average days per delivered unit | 36.78 | 34.18 | 34.53 |
| service_level | Requirement fill rate | 1.0000 | 0.7589 | 0.8515 |
| service_level | Customer demand delivered | 1.0000 | 0.7334 | 0.8510 |
| inventory | Mean stockout probability (live stock) | 0.0907 | 0.0907 | n/a |
| inventory | Expected units short (live stock) | 350.60 | 350.60 | n/a |
| inventory | Live product-warehouse pairs with no supply path | 0.0000 | 0.0000 | n/a |
| supplier_dependency | Largest supplier's share of units | 0.2411 | 0.2695 | 0.2402 |
| supplier_dependency | Products bought from one supplier | 44 | 41 | 43 |
| operational_risk | Unit-weighted supplier risk score | 55.12 | 50.57 | 49.56 |
| operational_risk | Share of units from high/critical-risk suppliers | 0.6261 | 0.5073 | 0.4522 |

### Demand +20%

Shock: [{"pct": 20.0, "type": "demand_change"}]. Re-optimised plans verified; 32.64 s; stored as scenario 56.

| group | kpi | baseline | plan unchanged | reoptimised |
| --- | --- | --- | --- | --- |
| cost | Procurement cost incl. lost sales | 2,540,974.92 | 3,372,436.28 | 3,090,850.53 |
| cost | Routing cost incl. lost sales | 1,987,607.48 | 2,628,274 | 2,385,128.98 |
| delivery_time | Average supply lead time (days) | 33.15 | 33.15 | 33.84 |
| delivery_time | Average days per delivered unit | 36.78 | 36.78 | 36.78 |
| service_level | Requirement fill rate | 1.0000 | 0.8333 | 0.9953 |
| service_level | Customer demand delivered | 1.0000 | 0.8333 | 1.0000 |
| inventory | Mean stockout probability (live stock) | 0.0907 | 0.1126 | n/a |
| inventory | Expected units short (live stock) | 350.60 | 527 | n/a |
| inventory | Live product-warehouse pairs with no supply path | 0.0000 | 0.0000 | n/a |
| supplier_dependency | Largest supplier's share of units | 0.2411 | 0.2411 | 0.2399 |
| supplier_dependency | Products bought from one supplier | 44 | 44 | 36 |
| operational_risk | Unit-weighted supplier risk score | 55.12 | 55.12 | 53.88 |
| operational_risk | Share of units from high/critical-risk suppliers | 0.6261 | 0.6261 | 0.5899 |

### Transport cost +15%

Shock: [{"pct": 15.0, "type": "transport_cost_change"}]. Re-optimised plans verified; 4.38 s; stored as scenario 57.

| group | kpi | baseline | plan unchanged | reoptimised |
| --- | --- | --- | --- | --- |
| cost | Procurement cost incl. lost sales | 2,540,974.92 | 2,544,688.38 | 2,544,686.58 |
| cost | Routing cost incl. lost sales | 1,987,607.48 | 1,997,576.17 | 1,997,576.17 |
| delivery_time | Average supply lead time (days) | 33.15 | 33.15 | 33.15 |
| delivery_time | Average days per delivered unit | 36.78 | 36.78 | 36.78 |
| service_level | Requirement fill rate | 1.0000 | 1.0000 | 1.0000 |
| service_level | Customer demand delivered | 1.0000 | 1.0000 | 1.0000 |
| inventory | Mean stockout probability (live stock) | 0.0907 | 0.0907 | n/a |
| inventory | Expected units short (live stock) | 350.60 | 350.60 | n/a |
| inventory | Live product-warehouse pairs with no supply path | 0.0000 | 0.0000 | n/a |
| supplier_dependency | Largest supplier's share of units | 0.2411 | 0.2411 | 0.2411 |
| supplier_dependency | Products bought from one supplier | 44 | 44 | 44 |
| operational_risk | Unit-weighted supplier risk score | 55.12 | 55.12 | 55.12 |
| operational_risk | Share of units from high/critical-risk suppliers | 0.6261 | 0.6261 | 0.6261 |

### Busiest inbound lane unavailable

Shock: [{"leg": "inbound", "lane": "S-115 to DC-RTM by CR-OCEAN (ocean)", "mode": "ocean", "type": "route_unavailable", "carrier": "CR-OCEAN", "route_id": 217}]. Re-optimised plans verified; 6.54 s; stored as scenario 58.

| group | kpi | baseline | plan unchanged | reoptimised |
| --- | --- | --- | --- | --- |
| cost | Procurement cost incl. lost sales | 2,540,974.92 | 2,709,715.29 | 2,634,844.82 |
| cost | Routing cost incl. lost sales | 1,987,607.48 | 2,129,579.69 | 1,989,258.22 |
| delivery_time | Average supply lead time (days) | 33.15 | 31.53 | 31.76 |
| delivery_time | Average days per delivered unit | 36.78 | 35.04 | 37.42 |
| service_level | Requirement fill rate | 1.0000 | 0.8133 | 0.9043 |
| service_level | Customer demand delivered | 1.0000 | 0.7878 | 1.0000 |
| inventory | Mean stockout probability (live stock) | 0.0907 | 0.0907 | n/a |
| inventory | Expected units short (live stock) | 350.60 | 350.60 | n/a |
| inventory | Live product-warehouse pairs with no supply path | 0.0000 | 0.0000 | n/a |
| supplier_dependency | Largest supplier's share of units | 0.2411 | 0.2514 | 0.2261 |
| supplier_dependency | Products bought from one supplier | 44 | 44 | 42 |
| operational_risk | Unit-weighted supplier risk score | 55.12 | 51.84 | 50.77 |
| operational_risk | Share of units from high/critical-risk suppliers | 0.6261 | 0.5403 | 0.4860 |

### Supplier lead time +5 days

Shock: [{"days": 5, "type": "lead_time_change", "supplier": "all", "suppliers_affected": 37}]. Re-optimised plans verified; 4.67 s; stored as scenario 59.

| group | kpi | baseline | plan unchanged | reoptimised |
| --- | --- | --- | --- | --- |
| cost | Procurement cost incl. lost sales | 2,540,974.92 | 2,665,841.32 | 2,546,710.53 |
| cost | Routing cost incl. lost sales | 1,987,607.48 | 1,987,607.48 | 1,987,607.48 |
| delivery_time | Average supply lead time (days) | 33.15 | 38.15 | 38.15 |
| delivery_time | Average days per delivered unit | 36.78 | 41.78 | 41.78 |
| service_level | Requirement fill rate | 1.0000 | 1.0000 | 1.0000 |
| service_level | Customer demand delivered | 1.0000 | 1.0000 | 1.0000 |
| inventory | Mean stockout probability (live stock) | 0.0907 | 0.1030 | n/a |
| inventory | Expected units short (live stock) | 350.60 | 449.60 | n/a |
| inventory | Live product-warehouse pairs with no supply path | 0.0000 | 0.0000 | n/a |
| supplier_dependency | Largest supplier's share of units | 0.2411 | 0.2411 | 0.2411 |
| supplier_dependency | Products bought from one supplier | 44 | 44 | 44 |
| operational_risk | Unit-weighted supplier risk score | 55.12 | 55.12 | 55.12 |
| operational_risk | Share of units from high/critical-risk suppliers | 0.6261 | 0.6261 | 0.6261 |

### Carrier CR-OCEAN unavailable

Shock: [{"type": "route_unavailable", "carrier": "CR-OCEAN", "routes_removed": 447}]. Re-optimised plans verified; 3.45 s; stored as scenario 60.

| group | kpi | baseline | plan unchanged | reoptimised |
| --- | --- | --- | --- | --- |
| cost | Procurement cost incl. lost sales | 2,540,974.92 | 3,660,990.85 | 3,290,648.15 |
| cost | Routing cost incl. lost sales | 1,987,607.48 | 2,846,203.88 | 2,370,327.94 |
| delivery_time | Average supply lead time (days) | 33.15 | 17.94 | 18 |
| delivery_time | Average days per delivered unit | 36.78 | 20.26 | 20.65 |
| service_level | Requirement fill rate | 1.0000 | 0.2997 | 0.5894 |
| service_level | Customer demand delivered | 1.0000 | 0.2560 | 0.6635 |
| inventory | Mean stockout probability (live stock) | 0.0907 | 0.1565 | n/a |
| inventory | Expected units short (live stock) | 350.60 | 1,291.30 | n/a |
| inventory | Live product-warehouse pairs with no supply path | 0.0000 | 33 | n/a |
| supplier_dependency | Largest supplier's share of units | 0.2411 | 0.6033 | 0.3231 |
| supplier_dependency | Products bought from one supplier | 44 | 13 | 23 |
| operational_risk | Unit-weighted supplier risk score | 55.12 | 56.21 | 50.47 |
| operational_risk | Share of units from high/critical-risk suppliers | 0.6261 | 0.8258 | 0.6005 |

### Demand +20% with lead time +5 days

Shock: [{"pct": 20.0, "type": "demand_change"}, {"days": 5, "type": "lead_time_change", "supplier": "all", "suppliers_affected": 37}]. Re-optimised plans verified; 36.9 s; stored as scenario 61.

| group | kpi | baseline | plan unchanged | reoptimised |
| --- | --- | --- | --- | --- |
| cost | Procurement cost incl. lost sales | 2,540,974.92 | 3,497,302.68 | 3,097,704.30 |
| cost | Routing cost incl. lost sales | 1,987,607.48 | 2,628,274 | 2,385,128.98 |
| delivery_time | Average supply lead time (days) | 33.15 | 38.15 | 38.84 |
| delivery_time | Average days per delivered unit | 36.78 | 41.78 | 41.78 |
| service_level | Requirement fill rate | 1.0000 | 0.8333 | 0.9953 |
| service_level | Customer demand delivered | 1.0000 | 0.8333 | 1.0000 |
| inventory | Mean stockout probability (live stock) | 0.0907 | 0.1274 | n/a |
| inventory | Expected units short (live stock) | 350.60 | 679.10 | n/a |
| inventory | Live product-warehouse pairs with no supply path | 0.0000 | 0.0000 | n/a |
| supplier_dependency | Largest supplier's share of units | 0.2411 | 0.2411 | 0.2399 |
| supplier_dependency | Products bought from one supplier | 44 | 44 | 36 |
| operational_risk | Unit-weighted supplier risk score | 55.12 | 55.12 | 53.88 |
| operational_risk | Share of units from high/critical-risk suppliers | 0.6261 | 0.6261 | 0.5899 |

## 6. Limitations

- Supply-side data is synthetic, so supplier, lane and capacity numbers show the method, not a real network (ADR 0007).
- Lost sales are priced at list price and delay at 1% of unit cost per day (assumptions in the configs). The cost columns move with them.
- Re-optimisation plans at monthly buckets: under a lead-time increase it assumes orders are placed earlier and charges the extra pipeline stock, while the unchanged plan pays the delay.
- Inventory uses a normal approximation around the Phase 7 forecast for both columns, which differs from Phase 7's empirical stockout probability (shown in the JSON). It covers the 39 product-warehouse pairs with a live forecast.
- The held-plan routing view shrinks downstream flows in proportion to lost inflow; it does not re-route anything.
- Alert thresholds are policy choices (configs/alerts.yaml) and were not tuned to the data; an admin can change them.
- Only the shipment-delay alerts could be checked against outcomes. The data ends on 2018-01-31, so stockout, capacity and supplier alerts at the last date cannot be verified.

## Figures

![01_alert_runs](figures/01_alert_runs.png)
![02_scenario_impact](figures/02_scenario_impact.png)
