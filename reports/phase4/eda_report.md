# NEXUS Phase 4: exploratory data analysis and business intelligence

Generated 2026-12-08T10:06:35+00:00 by `python scripts/run_eda.py` from the database loaded by the Phase 3 ETL. Every number below is computed at run time; nothing is typed by hand. Each section states the origin of its data: **real** (DataCo), **derived** (computed from real data) or **synthetic** (generated in Phase 3 because DataCo has no supply-side data). Findings on synthetic data describe the generator, not a real business.

## 1. Headline KPIs

| KPI | value | unit | origin | note |
| --- | --- | --- | --- | --- |
| Total shipments | 65,752 | shipments | real | Count of shipments whose order date is in the period |
| On-time delivery | 42.69 | % | real | Delivered shipments with actual transit days <= promised, divided by delivered shipments (cancelled excluded) |
| Delayed shipments | 36,048 | shipments | real | Delivered shipments with actual transit days > promised (the dataset has no open shipments) |
| Cancelled shipments | 2,855 | shipments | real | Shipments with delivery status 'Shipping canceled' |
| Average delay of late shipments | 1.62 | days | real | Mean of (actual - promised transit days) over late shipments |
| Order value delivered late | 18,082,555.11 | USD | real | Sum of net order value of late shipments. Realised, not predicted: the predicted 'estimated disruption exposure' needs Phase 5 probabilities |
| Share of order value delivered late | 54.71 | % | real | Late order value divided by total order value |
| Transportation cost | 600,843.16 | USD | synthetic | Sum of shipment freight cost (synthetic lane cost per unit x units) |
| Procurement cost | 30,753,567.52 | USD | synthetic | Sum of purchase order quantity x unit price |
| Supplier order fulfilment rate | 98.06 | % | synthetic | Units received / units ordered, over received purchase orders |
| Supplier on-time delivery | 83.08 | % | synthetic | Received purchase orders with received date <= expected date / received purchase orders |
| Supplier defect rate | 2.29 | % | synthetic | Defective units / received units |
| Supplier concentration (spend HHI) | 0.62 | index 0-1 | synthetic | Herfindahl index of supplier spend shares within each department; value shown is the mean over departments (1 = single supplier) |
| Inventory availability | 97.01 | % | synthetic | Active SKU-warehouse pairs (demand in the last 8 weeks) with on-hand > 0, as of 2018-02-11 |
| Median days of supply | 298.10 | days | synthetic | Median over active pairs of on-hand / average daily demand of the last 8 weeks |
| Units not served from stock | 7.38 | % | synthetic | Stockout units / demanded units over the simulated history |
| Stockout risk (SKU-warehouse pairs) | n/a | pairs | derived | Needs demand forecasts (Phase 7) |
| High-risk shipments | n/a | shipments | derived | Needs the delay model (Phase 5); DataCo has no open shipments |
| Estimated disruption exposure | n/a | USD | derived | Needs Phase 5 probabilities; see late_order_value for the realised figure |
| Supplier risk index | n/a | index 0-100 | derived | Needs supplier risk scores (Phase 6) |
| Forecast accuracy (WAPE) | n/a | % | derived | Needs forecasts (Phase 7) |

KPIs marked n/a need a later phase (delay model, risk scores, forecasts) and are deliberately not estimated here.

## 2. Key findings and business insights

1. **Lateness is a shipping-mode problem, not a customer, market or product problem (real).** Shipping mode has Cramér's V 0.48 with the late flag. 7 of 9 order-time features (order_region, order_month, department, market, order_dow, payment_type, customer_segment) show no association at p < 0.01, and within Second Class and Standard Class none of the other features is significant (smallest p 0.127). Action: fix promises per mode rather than chasing segments or regions.
2. **First Class misses its promise on 100.0% of 9,602 deliveries (real).** Every First Class order is promised 1 day(s) and takes 2. Second Class is late 80.0% of the time. These two premium modes carry 54.1% of the late order value. Action: re-quote First Class to its actual transit time (or fix the carrier SLA); it is the single largest, cheapest win.
3. **Same Day lateness is fully explained by a 12:00 cut-off (real).** Orders placed before noon are late 0.0% of the time and orders from noon onwards 100.0%. Action: show customers a noon cut-off, or stop offering Same Day after 12:00.
4. **Baselines for Phase 5.** Always predicting 'late' is right 57.31% of the time, shipping mode alone 69.64%, and mode plus the Same Day cut-off 72.26%. A delay model is only useful if it beats 72.26% on a time-based hold-out; the remaining variation inside Second and Standard Class looks random.
5. **Performance does not drift over time (real).** On-time delivery stays between 40.1% and 45.0% across 37 months; a chi-square test of equal late rates across months gives p = 0.973. Order value is not related to lateness (median 455.95 late vs 457.56 on time, Mann-Whitney p = 0.367).
6. **Demand is concentrated and stable (derived).** 8 of 118 products make 82.8% of units (class A), and all of them have weekly CV below 0.5 (class X). Day of week has no effect (Kruskal-Wallis p = 0.805) and the month index stays between 0.96 and 1.02. Forecasting effort should go to the A products; the long tail is intermittent.
7. **October 2017 is a break, not a trend (derived).** Weekly demand falls from about 2,382 units (last 26 weeks before) to about 465 after, while the number of active products shrinks. Phase 7 must train before the break or model it explicitly.
8. **Supplier risk sits in a few places (synthetic).** 3 departments rely on a single supplier (HHI = 1) and 29 products are single-sourced. Supplier on-time delivery ranges from 40.0% to 100.0% (median 87.0%). The generator check confirms the synthetic data carries the intended signal: observed late rate vs hidden late probability Spearman 0.58 (p = 1.51e-04), defects 0.91.
9. **Capacity is a local, not a network, problem (synthetic).** Median average route utilisation is 29.6%, but 22 of 184 outbound routes exceed 90% in their peak week and 2 exceed capacity. The top 10 of 23 lanes carry 73.3% of units.
10. **Inventory is both short and heavy (synthetic).** Stockouts range from 4.2% to 15.7% of demanded units by warehouse, while annual turns are only 0.49 to 2.41 even before the break. After the break 1,012 warehouse-product pairs hold stock with no demand in the last 12 weeks (11,227,970 USD at cost). This is a property of the Phase 3 (s,S) parameters and the real product-mix change, and is the case Phase 8 optimisation should improve.

## 3. Shipments (real data)

### 3.1 Univariate

| index | count | mean | std | min | 5% | 50% | 95% | max | skew |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| order value (USD, net) | 65,752.00 | 502.71 | 320.95 | 7.49 | 52.48 | 455.95 | 1,087.45 | 2,768.41 | 0.62 |
| units per order | 65,752.00 | 5.84 | 4.17 | 1.00 | 1.00 | 5.00 | 13.00 | 24.00 | 0.66 |
| lines per order | 65,752.00 | 2.75 | 1.48 | 1.00 | 1.00 | 3.00 | 5.00 | 5.00 | 0.20 |
| actual transit days | 65,752.00 | 3.50 | 1.62 | 0.00 | 1.00 | 3.00 | 6.00 | 6.00 | 0.08 |

**shipping_mode**

| shipping_mode | shipments | share_pct |
| --- | --- | --- |
| Standard Class | 39,324 | 59.81 |
| Second Class | 12,778 | 19.43 |
| First Class | 10,079 | 15.33 |
| Same Day | 3,571 | 5.43 |

**market**

| market | shipments | share_pct |
| --- | --- | --- |
| Europe | 18,561 | 28.23 |
| Pacific Asia | 17,577 | 26.73 |
| LATAM | 17,181 | 26.13 |
| USCA | 8,579 | 13.05 |
| Africa | 3,854 | 5.86 |

**customer_segment**

| customer_segment | shipments | share_pct |
| --- | --- | --- |
| Consumer | 34,119 | 51.89 |
| Corporate | 19,856 | 30.20 |
| Home Office | 11,777 | 17.91 |

**payment_type**

| payment_type | shipments | share_pct |
| --- | --- | --- |
| DEBIT | 25,340 | 38.54 |
| TRANSFER | 18,077 | 27.49 |
| PAYMENT | 15,086 | 22.94 |
| CASH | 7,249 | 11.02 |

**department**

| department | shipments | share_pct |
| --- | --- | --- |
| Mixed | 41,471 | 63.07 |
| Fan Shop | 7,609 | 11.57 |
| Apparel | 6,485 | 9.86 |
| Golf | 2,728 | 4.15 |
| Discs Shop | 2,026 | 3.08 |
| Technology | 1,465 | 2.23 |
| Outdoors | 1,136 | 1.73 |
| Footwear | 1,075 | 1.63 |
| Fitness | 498 | 0.76 |
| Pet Shop | 492 | 0.75 |
| Book Shop | 405 | 0.62 |
| Health and Beauty | 362 | 0.55 |

**delivery_status**

| delivery_status | shipments | share_pct |
| --- | --- | --- |
| Late delivery | 36,048 | 54.82 |
| Advance shipping | 15,127 | 23.01 |
| Shipping on time | 11,722 | 17.83 |
| Shipping canceled | 2,855 | 4.34 |

![12_order_value.png](figures/12_order_value.png)

### 3.2 Bivariate: what is associated with lateness

![01_late_rate_by_mode.png](figures/01_late_rate_by_mode.png)

| shipping_mode | delivered | late | late_rate | ci_low | ci_high |
| --- | --- | --- | --- | --- | --- |
| First Class | 9,602 | 9,602 | 1.00 | 1.00 | 1.00 |
| Same Day | 3,407 | 1,648 | 0.48 | 0.47 | 0.50 |
| Second Class | 12,256 | 9,803 | 0.80 | 0.79 | 0.81 |
| Standard Class | 37,632 | 14,995 | 0.40 | 0.39 | 0.40 |

![03_late_association_strength.png](figures/03_late_association_strength.png)

| feature | levels | cramers_v_overall | p_overall | p_within_First Class | p_within_Same Day | p_within_Second Class | p_within_Standard Class |
| --- | --- | --- | --- | --- | --- | --- | --- |
| shipping_mode | 4 | 0.4807 | 0.0000 |  |  |  |  |
| order_hour | 24 | 0.0642 | 6.32e-42 |  | 0.0000 | 0.9744 | 0.8636 |
| order_region | 23 | 0.0221 | 0.1031 |  | 0.0112 | 0.9262 | 0.2012 |
| order_month | 37 | 0.0185 | 0.9725 |  | 9.54e-07 | 0.9998 | 0.9908 |
| department | 12 | 0.0145 | 0.2786 |  | 0.0098 | 0.3802 | 0.4058 |
| market | 5 | 0.0071 | 0.5289 |  | 0.4573 | 0.9139 | 0.6940 |
| order_dow | 7 | 0.0052 | 0.9461 |  | 0.3834 | 0.7015 | 0.8723 |
| payment_type | 4 | 0.0048 | 0.6958 |  | 0.8703 | 0.8175 | 0.4975 |
| customer_segment | 3 | 0.0041 | 0.5882 |  | 0.3173 | 0.2992 | 0.1268 |

Cramér's V is bias-uncorrected; p-values are chi-square tests of independence on delivered shipments. `p_within_<mode>` repeats the test inside one shipping mode, which removes the mode effect. Same Day and First Class have constant or fully determined outcomes, so their within-mode tests are empty or degenerate.

![02_same_day_late_by_hour.png](figures/02_same_day_late_by_hour.png)

### 3.3 Multivariate: baselines

![11_baseline_rules.png](figures/11_baseline_rules.png)

| rule | accuracy | precision_late | recall_late | f1_late |
| --- | --- | --- | --- | --- |
| always predict the majority class | 0.5731 | 0.5731 | 1.0000 | 0.7286 |
| shipping mode only | 0.6964 | 0.8878 | 0.5383 | 0.6702 |
| shipping mode + Same Day order hour >= 12 | 0.7226 | 0.8956 | 0.5840 | 0.7070 |

### 3.4 Over time

![04_monthly_otd.png](figures/04_monthly_otd.png)

### 3.5 Financial exposure by mode

| shipping_mode | order_value | late_order_value | freight_cost_synthetic | units | late_value_share_pct | freight_per_unit_synthetic |
| --- | --- | --- | --- | --- | --- | --- |
| First Class | 4,860,949.70 | 4,860,949.70 | 93,355.41 | 56,534.00 | 100.00 | 1.65 |
| Same Day | 1,666,710.75 | 787,236.72 | 36,308.42 | 19,970.00 | 47.23 | 1.82 |
| Second Class | 6,160,630.86 | 4,918,062.75 | 112,222.58 | 71,850.00 | 79.83 | 1.56 |
| Standard Class | 18,956,373.44 | 7,516,305.94 | 333,334.38 | 219,237.00 | 39.65 | 1.52 |

Freight cost is synthetic (Phase 3 lane cost per unit). Order arrival: 83.8% of consecutive orders are exactly 21 minutes apart, which indicates the source timestamps were generated on a fixed grid (recorded as limitation L12).

## 4. Suppliers (synthetic data)

![07_supplier_otd_vs_defects.png](figures/07_supplier_otd_vs_defects.png)

| supplier | department | purchase_orders | otd_pct | avg_delay_days | fill_rate_pct | defect_rate_pct | spend | price_cv_pct | spend_share_in_department_pct | products | primary_for | sole_source_for |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S-101 | Fitness | 129 | 93.80 | 2.63 | 99.44 | 1.06 | 152,554.08 | 3.68 | 28.83 | 12 | 5 | 1 |
| S-102 | Fitness | 16 | 92.86 | 1.00 | 99.13 | 1.75 | 147,617.86 | 4.21 | 27.90 | 7 | 1 | 0 |
| S-103 | Fitness | 53 | 60.38 | 3.43 | 98.09 | 0.45 | 63,043.89 | 5.34 | 11.91 | 6 | 3 | 0 |
| S-104 | Fitness | 47 | 85.11 | 3.86 | 100.00 | 1.05 | 37,979.20 | 4.30 | 7.18 | 6 | 3 | 0 |
| S-105 | Fitness | 111 | 98.20 | 1.00 | 97.38 | 2.51 | 127,946.03 | 5.40 | 24.18 | 8 | 3 | 1 |
| S-106 | Footwear | 52 | 94.23 | 9.67 | 99.71 | 2.32 | 452,913.28 | 4.75 | 15.05 | 11 | 2 | 2 |
| S-107 | Footwear | 123 | 78.05 | 4.78 | 98.96 | 2.70 | 2,123,070.83 | 2.03 | 70.54 | 10 | 6 | 1 |
| S-108 | Footwear | 108 | 71.30 | 2.68 | 99.59 | 2.65 | 299,341.21 | 2.98 | 9.95 | 6 | 3 | 0 |
| S-109 | Footwear | 99 | 80.81 | 2.63 | 99.74 | 0.74 | 62,546.28 | 3.67 | 2.08 | 6 | 2 | 0 |
| S-110 | Footwear | 94 | 82.98 | 3.88 | 98.83 | 2.27 | 71,941.14 | 3.60 | 2.39 | 8 | 2 | 0 |
| S-111 | Apparel | 14 | 83.33 | 2.50 | 100.00 | 1.32 | 381,912.40 | 2.10 | 6.11 | 6 | 4 | 1 |
| S-112 | Apparel | 17 | 52.94 | 2.75 | 97.60 | 2.02 | 869,611.32 | 2.64 | 13.92 | 4 | 1 | 0 |
| S-113 | Apparel | 66 | 79.37 | 1.77 | 99.71 | 1.77 | 1,962,782.86 | 2.74 | 31.43 | 5 | 2 | 0 |
| S-114 | Apparel | 82 | 90.24 | 2.13 | 95.22 | 2.98 | 3,031,461.02 | 4.68 | 48.54 | 5 | 1 | 0 |
| S-115 | Golf | 206 | 67.96 | 2.09 | 98.58 | 1.90 | 2,442,527.28 | 5.42 | 89.52 | 8 | 3 | 1 |
| S-116 | Golf | 134 | 81.34 | 1.40 | 99.34 | 1.58 | 201,053.75 | 3.85 | 7.37 | 5 | 3 | 0 |
| S-117 | Golf | 98 | 88.78 | 1.55 | 98.48 | 1.89 | 82,770.99 | 1.74 | 3.03 | 4 | 2 | 0 |
| S-118 | Golf | 5 | 100.00 |  | 100.00 | 2.00 | 2,016.34 | 1.58 | 0.07 | 2 | 0 | 0 |
| S-119 | Outdoors | 149 | 79.19 | 1.39 | 99.49 | 2.65 | 204,898.20 | 2.71 | 16.82 | 12 | 5 | 1 |
| S-120 | Outdoors | 277 | 73.65 | 3.51 | 98.61 | 0.27 | 143,854.15 | 4.95 | 11.81 | 20 | 10 | 3 |
| S-121 | Outdoors | 166 | 96.39 | 2.00 | 99.10 | 1.38 | 104,346.20 | 6.17 | 8.57 | 13 | 6 | 2 |
| S-122 | Outdoors | 139 | 87.05 | 2.94 | 100.00 | 0.93 | 159,699.09 | 5.59 | 13.11 | 20 | 7 | 2 |
| S-123 | Outdoors | 239 | 91.63 | 3.85 | 97.11 | 2.10 | 230,797.78 | 1.22 | 18.95 | 18 | 10 | 3 |
| S-124 | Outdoors | 158 | 81.65 | 5.03 | 98.82 | 0.41 | 123,259.59 | 1.99 | 10.12 | 20 | 4 | 2 |
| S-125 | Outdoors | 226 | 85.40 | 6.06 | 98.97 | 2.56 | 152,526.52 | 3.64 | 12.52 | 21 | 6 | 0 |
| S-126 | Outdoors | 198 | 93.43 | 3.85 | 99.41 | 1.35 | 98,856.04 | 5.46 | 8.11 | 7 | 5 | 0 |
| S-127 | Fan Shop | 14 | 100.00 |  | 96.85 | 2.61 | 401,440.49 | 2.98 | 3.06 | 5 | 1 | 0 |
| S-128 | Fan Shop | 170 | 68.82 | 3.32 | 98.79 | 2.60 | 9,072,009.38 | 2.06 | 69.23 | 7 | 3 | 2 |
| S-129 | Fan Shop | 214 | 82.71 | 3.30 | 97.55 | 2.81 | 3,483,024.78 | 1.12 | 26.58 | 6 | 3 | 0 |
| S-130 | Fan Shop | 62 | 90.32 | 3.17 | 98.91 | 1.04 | 147,139.16 | 3.20 | 1.12 | 5 | 2 | 0 |
| S-131 | Book Shop | 3 | 100.00 |  | 100.00 | 1.90 | 20,082.85 | 1.83 | 100.00 | 1 | 1 | 1 |
| S-132 | Discs Shop | 9 | 100.00 |  | 100.00 | 1.37 | 216,905.23 | 2.72 | 65.18 | 3 | 3 | 2 |
| S-133 | Discs Shop | 7 | 100.00 |  | 100.00 | 0.98 | 115,858.80 | 3.73 | 34.82 | 2 | 1 | 1 |
| S-134 | Technology | 5 | 40.00 | 4.00 | 100.00 | 1.44 | 794,504.61 | 2.12 | 23.24 | 2 | 0 | 0 |
| S-135 | Technology | 13 | 90.00 | 8.00 | 100.00 | 2.80 | 2,624,192.44 | 4.84 | 76.76 | 3 | 3 | 1 |
| S-136 | Pet Shop | 3 | 100.00 |  | 100.00 | 1.43 | 46,493.78 | 0.27 | 100.00 | 1 | 1 | 1 |
| S-137 | Health and Beauty | 3 | 100.00 |  | 100.00 | 1.39 | 100,588.67 | 2.45 | 100.00 | 1 | 1 | 1 |

### 4.1 Concentration and single sourcing

| department | products | single_sourced | single_sourced_units_pct | spend_hhi |
| --- | --- | --- | --- | --- |
| Outdoors | 53 | 13 | 24.21 | 0.14 |
| Footwear | 15 | 3 | 0.58 | 0.53 |
| Fitness | 15 | 2 | 13.90 | 0.24 |
| Fan Shop | 9 | 2 | 13.44 | 0.55 |
| Golf | 8 | 1 | 31.99 | 0.81 |
| Apparel | 8 | 1 | 0.21 | 0.36 |
| Discs Shop | 4 | 3 | 78.54 | 0.55 |
| Technology | 3 | 1 | 29.30 | 0.64 |
| Book Shop | 1 | 1 | 100.00 | 1.00 |
| Pet Shop | 1 | 1 | 100.00 | 1.00 |
| Health and Beauty | 1 | 1 | 100.00 | 1.00 |

Generator sanity check (reads `synthetic_truth`, used only here as a test of the generator): {'spearman_observed_late_vs_hidden_late_prob': 0.5833, 'p_late': 0.00015146898919645677, 'spearman_observed_defects_vs_hidden_defect_rate': 0.9101, 'p_defects': 5.910779589597974e-15, 'deteriorating_suppliers': 4}

## 5. Logistics bottlenecks (real flows on synthetic network)

![09_top_lanes.png](figures/09_top_lanes.png)

| warehouse_code | shipments | units | late_rate | unit_share_pct |
| --- | --- | --- | --- | --- |
| DC-RTM | 13,127 | 73,504 | 0.58 | 20.00 |
| WH-MEX | 9,001 | 59,540 | 0.57 | 16.20 |
| DC-MEM | 5,351 | 35,397 | 0.58 | 9.63 |
| WH-GRU | 4,738 | 30,978 | 0.57 | 8.43 |
| WH-BOM | 5,154 | 27,698 | 0.58 | 7.54 |
| WH-SYD | 4,175 | 19,592 | 0.57 | 5.33 |
| WH-MAD | 3,390 | 18,676 | 0.56 | 5.08 |
| DC-SIN | 4,173 | 18,062 | 0.58 | 4.91 |
| DC-PTY | 2,675 | 17,400 | 0.56 | 4.73 |
| WH-LAX | 2,536 | 16,635 | 0.57 | 4.53 |
| WH-SHA | 3,351 | 14,971 | 0.57 | 4.07 |
| DC-JNB | 1,982 | 13,107 | 0.58 | 3.57 |
| WH-LOS | 1,707 | 11,498 | 0.55 | 3.13 |
| WH-WAW | 1,246 | 8,470 | 0.58 | 2.30 |
| WH-YYZ | 291 | 2,063 | 0.53 | 0.56 |

![10_route_utilisation.png](figures/10_route_utilisation.png)

| route_id | warehouse | dest_region | mode | carrier | weekly_capacity_units | peak_week_units | peak_utilisation_pct | avg_utilisation_pct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 563 | DC-JNB | East Africa | Second Class | CR-SWIFT | 63 | 69.00 | 109.50 | 37.80 |
| 679 | WH-BOM | West Asia | Same Day | CR-SWIFT | 55 | 58.00 | 105.50 | 32.60 |
| 531 | DC-PTY | Caribbean | Second Class | CR-SWIFT | 135 | 133.00 | 98.50 | 33.10 |
| 584 | WH-WAW | Eastern Europe | Same Day | CR-METRO | 60 | 59.00 | 98.30 | 29.30 |
| 649 | DC-JNB | Southern Africa | First Class | CR-SWIFT | 66 | 64.00 | 97.00 | 21.90 |
| 660 | WH-MAD | Southern Europe | Second Class | CR-METRO | 107 | 103.00 | 96.30 | 33.90 |
| 628 | WH-BOM | South Asia | Second Class | CR-METRO | 139 | 131.00 | 94.20 | 20.90 |
| 664 | DC-MEM | US Center | Same Day | CR-METRO | 51 | 48.00 | 94.10 | 32.50 |
| 627 | WH-BOM | South Asia | Second Class | CR-GLOBX | 139 | 130.00 | 93.50 | 21.40 |
| 669 | DC-MEM | US Center | Standard Class | CR-GLOBX | 319 | 298.00 | 93.40 | 55.20 |
| 585 | WH-WAW | Eastern Europe | First Class | CR-SWIFT | 75 | 70.00 | 93.30 | 44.30 |
| 568 | DC-MEM | East of USA | Same Day | CR-METRO | 60 | 56.00 | 93.30 | 44.10 |
| 623 | WH-BOM | South Asia | Same Day | CR-SWIFT | 67 | 62.00 | 92.50 | 16.10 |
| 607 | WH-SYD | Oceania | Same Day | CR-SWIFT | 111 | 102.00 | 91.90 | 18.60 |
| 543 | WH-MEX | Central America | Same Day | CR-SWIFT | 111 | 102.00 | 91.90 | 35.80 |

Carrier vs lateness within each mode (carriers are assigned synthetically, so no effect is expected):

| index | carriers | cramers_v | p_value |
| --- | --- | --- | --- |
| First Class | 3.00 |  |  |
| Same Day | 2.00 | 0.00 | 0.84 |
| Second Class | 3.00 | 0.01 | 0.57 |
| Standard Class | 4.00 | 0.01 | 0.78 |

## 6. Product demand (derived from real order lines)

![05_weekly_demand.png](figures/05_weekly_demand.png)

![06_product_pareto.png](figures/06_product_pareto.png)

STL on 142 pre-break weeks (period 52): {'seasonal_strength': 0.5913, 'trend_strength': 0.0851, 'linear_trend_units_per_week': -0.922, 'linear_trend_p': 4.2188456225989946e-05}. With under three yearly cycles the seasonal strength is an upper bound; the month index above shows the seasonal amplitude is small.

ABC (units) x XYZ (weekly CV):

| abc | X | Y | Z |
| --- | --- | --- | --- |
| A | 8 | 0 | 0 |
| B | 1 | 36 | 0 |
| C | 18 | 35 | 19 |

| product_id | name | units | cum_share_pct | abc | cv | xyz | weeks_active |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 365 | Perfect Fitness Perfect Rip Deck | 70,575 | 19.20 | A | 0.12 | X | 145 |
| 502 | Nike Men's Dri-FIT Victory Golf Polo | 60,232 | 35.58 | A | 0.13 | X | 145 |
| 1,014 | O'Brien Men's Neoprene Life Vest | 55,333 | 50.64 | A | 0.14 | X | 145 |
| 191 | Nike Men's Free 5.0+ Running Shoe | 35,079 | 60.18 | A | 0.14 | X | 145 |
| 627 | Under Armour Girls' Toddler Spine Surge Runni | 30,380 | 68.45 | A | 0.16 | X | 145 |
| 403 | Nike Men's CJ Elite 2 TD Football Cleat | 21,263 | 74.23 | A | 0.13 | X | 145 |
| 1,004 | Field & Stream Sportsman 16 Gun Fire Safe | 16,595 | 78.74 | A | 0.13 | X | 145 |
| 1,073 | Pelican Sunstream 100 Kayak | 14,840 | 82.78 | A | 0.14 | X | 145 |
| 957 | Diamondback Women's Serene Classic Comfort Bi | 13,157 | 86.36 | B | 0.12 | X | 145 |
| 977 | ENO Atlas Hammock Straps | 965 | 86.62 | B | 0.71 | Y | 121 |
| 116 | Nike Men's Comfort 2 Slide | 954 | 86.88 | B | 0.71 | Y | 120 |
| 885 | Team Golf St. Louis Cardinals Putter Grip | 920 | 87.13 | B | 0.73 | Y | 119 |
| 44 | adidas Men's F10 Messi TRX FG Soccer Cleat | 912 | 87.38 | B | 0.79 | Y | 120 |
| 565 | adidas Youth Germany Black/Red Away Match Soc | 907 | 87.63 | B | 0.69 | Y | 121 |
| 728 | LIJA Women's Eyelet Sleeveless Golf Polo | 903 | 87.87 | B | 0.70 | Y | 120 |

Day-of-week index (0 = Monday): 0: 0.992, 1: 0.997, 2: 0.994, 3: 1.002, 4: 1.010, 5: 0.999, 6: 1.006

## 7. Inventory (synthetic simulation driven by real demand)

![08_warehouse_stockouts.png](figures/08_warehouse_stockouts.png)

| warehouse | capacity_units | stockout_units_pct | stockout_weeks_pct | avg_on_hand | peak_capacity_use_pct |
| --- | --- | --- | --- | --- | --- |
| WH-LOS | 9,943 | 15.67 | 10.76 | 6,433.00 | 76.50 |
| WH-LAX | 14,278 | 14.63 | 9.65 | 8,610.00 | 70.10 |
| WH-SYD | 26,080 | 10.81 | 9.18 | 11,471.00 | 63.90 |
| DC-MEM | 25,944 | 10.44 | 10.12 | 14,690.00 | 67.10 |
| WH-YYZ | 6,381 | 9.60 | 6.74 | 3,929.00 | 68.80 |
| DC-JNB | 12,589 | 9.47 | 8.01 | 6,791.00 | 62.80 |
| WH-GRU | 18,157 | 7.78 | 8.33 | 9,421.00 | 64.70 |
| WH-SHA | 12,847 | 7.13 | 3.35 | 5,369.00 | 73.60 |
| DC-PTY | 11,532 | 6.81 | 4.71 | 6,530.00 | 64.40 |
| WH-MEX | 27,140 | 6.36 | 7.33 | 14,025.00 | 65.50 |
| DC-SIN | 23,566 | 6.08 | 3.44 | 8,596.00 | 70.20 |
| WH-MAD | 15,358 | 5.70 | 5.60 | 6,349.00 | 66.10 |
| DC-RTM | 44,602 | 4.64 | 6.37 | 16,744.00 | 62.70 |
| WH-BOM | 14,466 | 4.48 | 3.87 | 6,303.00 | 66.00 |
| WH-WAW | 6,990 | 4.16 | 2.02 | 4,812.00 | 76.80 |

| warehouse | avg_stock_value_at_cost | annual_turns | annual_turns_pre_break |
| --- | --- | --- | --- |
| WH-YYZ | 187,215.00 | 0.35 | 0.49 |
| WH-SYD | 594,818.00 | 0.76 | 0.86 |
| DC-SIN | 484,144.00 | 0.92 | 1.04 |
| DC-PTY | 289,332.00 | 0.97 | 1.14 |
| WH-LAX | 412,779.00 | 0.99 | 1.30 |
| WH-GRU | 478,717.00 | 1.04 | 1.24 |
| WH-LOS | 315,082.00 | 1.10 | 1.60 |
| WH-SHA | 323,764.00 | 1.13 | 1.26 |
| WH-MAD | 343,146.00 | 1.20 | 1.48 |
| WH-WAW | 238,703.00 | 1.24 | 1.77 |
| DC-MEM | 735,432.00 | 1.26 | 1.66 |
| DC-JNB | 336,221.00 | 1.31 | 1.88 |
| WH-MEX | 713,912.00 | 1.37 | 1.64 |
| DC-RTM | 972,468.00 | 1.72 | 2.32 |
| WH-BOM | 328,181.00 | 1.94 | 2.41 |

Days of supply over active pairs at the last snapshot: {'count': 67.0, 'mean': 875.2, 'std': 2869.0, 'min': 0.0, '10%': 56.0, '25%': 128.2, '50%': 298.1, '75%': 618.5, '90%': 1211.2, 'max': 23128.0}

Dead stock (no demand in the last 12 weeks, on hand > 0): {'pairs': 1012.0, 'units': 161782.0, 'value_at_cost': 11227969.67}

## 8. Methods and caveats

- Delivered shipments exclude cancellations (status 'Shipping canceled'); cancelled shipments are never late by definition.
- Confidence intervals are 95% Wilson score intervals. Tests: chi-square of independence, Mann-Whitney U, Kruskal-Wallis, Spearman rank correlation, ordinary least squares slope for the trend.
- Synthetic sections describe the Phase 3 generator (seed 42). They are useful to build and test the platform, not as evidence about real suppliers, carriers or warehouses.
- With 65,752 shipments very small effects reach significance; effect sizes (Cramér's V) are reported next to every p-value.
