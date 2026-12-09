# NEXUS executive risk report

Generated 2026-12-09 12:11 UTC. The DataCo order history ends in January 2018, so 'latest' means early 2018. Supply-side data (suppliers, purchase orders, stock, carriers, contracts) is SYNTHETIC.

## Executive summary

- On-time delivery is 42.69% over the full order history (real data) [T1].
- 5 of the 5 riskiest suppliers are rated critical; the riskiest is S-115 with a heuristic score of 66.6 (synthetic purchase orders) [T3].
- The most critical network node is CR-OCEAN (carrier): losing it cuts 60769 units of demand [T6].
- 12 product-warehouse pairs are flagged for reorder; the highest stockout probability is 0.636 for Fighting video games at WH-BOM [T5].
- The live procurement plan is infeasible (demand, supplier_capacity conflict), so only minimum-shortfall proposals exist [T7].
- 20 optimisation proposals are waiting for human approval [T8].

_Summary written by rules from the tables below._

## T1. Delivery performance

Source: `kpi_summary`; mix of real demand and synthetic supply data.

| label | value | unit | data_origin |
| --- | --- | --- | --- |
| Total shipments | 65752 | shipments | real |
| On-time delivery | 42.69 | % | real |
| Delayed shipments | 36048 | shipments | real |
| Cancelled shipments | 2855 | shipments | real |
| Average delay of late shipments | 1.62 | days | real |
| Order value delivered late | 18,082,555.11 | USD | real |
| Share of order value delivered late | 54.71 | % | real |
| Transportation cost | 600,843.16 | USD | synthetic |

Notes: KPIs over the full history unless the label says otherwise.

## T2. On-time delivery, last 6 months

Source: `kpi_trend`; real DataCo data; as of 2018-01-01.

| month | value |
| --- | --- |
| 2017-08-01 | 42.12 |
| 2017-09-01 | 42.62 |
| 2017-10-01 | 43.68 |
| 2017-11-01 | 42.13 |
| 2017-12-01 | 42.29 |
| 2018-01-01 | 41.34 |

Notes: DataCo orders end in January 2018; October 2017 onwards is a different regime (limitation L4).

## T3. Riskiest suppliers

Source: `supplier_risk`; derived by NEXUS models from real and synthetic data; as of 2018-02-01.

| supplier_code | country | risk_score | risk_category | reliability_score | on_time_rate |
| --- | --- | --- | --- | --- | --- |
| S-115 | India | 66.6 | critical | 59.2 | 0.648 |
| S-128 | Turkey | 64.7 | critical | 57.2 | 0.621 |
| S-107 | China | 62.1 | critical | 65 | 0.805 |
| S-135 | Taiwan | 60.3 | critical | 70 | 0.857 |
| S-137 | United States | 60.2 | critical | 72.4 | 0.845 |

Showing 5 of 34 rows.

Notes: risk score is labelled heuristic: it is not validated as a predictor of lateness (ADR 0004); computed from SYNTHETIC purchase orders.

## T4. Predicted late-delivery risk by shipping mode

Source: `shipment_delay_risk`; derived by NEXUS models from real and synthetic data.

| group_value | shipments | mean_late_probability | high_or_critical |
| --- | --- | --- | --- |
| First Class | 321 | 0.999 | 321 |
| Second Class | 425 | 0.797 | 425 |
| Same Day | 112 | 0.449 | 50 |
| Standard Class | 1179 | 0.393 | 0 |

Notes: model trained on the REAL late label; it adds little over the shipping-mode rule (limitation L12, ADR 0003); latest scoring batch of the production model.

## T5. Stockout risk (items to reorder)

Source: `inventory_risk`; mix of real demand and synthetic supply data; as of 2018-01-29.

| warehouse_code | product | on_hand | reorder_point | stockout_probability |
| --- | --- | --- | --- | --- |
| WH-BOM | Fighting video games | 0 | 520 | 0.636 |
| WH-SYD | DVDs | 18 | 104 | 0.415 |
| WH-BOM | Adult dog supplies | 37 | 125 | 0.313 |
| WH-BOM | First aid kit | 32 | 97 | 0.286 |
| WH-BOM | Toys | 82 | 172 | 0.226 |
| DC-SIN | Fighting video games | 498 | 746 | 0.143 |
| WH-SYD | Toys | 88 | 416 | 0.138 |
| WH-SHA | Fighting video games | 194 | 576 | 0.115 |

Showing 8 of 12 rows.

Notes: real demand, SYNTHETIC stock levels; stockout probability from the empirical forecast-error distribution (ADR 0005).

## T6. Most critical network nodes

Source: `network_critical_nodes`; mix of real demand and synthetic supply data; as of 2018-02-01.

| label | node_type | criticality | units_lost | share_units_lost |
| --- | --- | --- | --- | --- |
| CR-OCEAN | carrier | critical | 60769 | 0.6587 |
| DC-RTM | dc | critical | 30745 | 0.3333 |
| WH-MEX | warehouse | critical | 27213 | 0.295 |
| WH-GRU | warehouse | critical | 13644 | 0.1479 |
| WH-MAD | warehouse | high | 7652 | 0.0829 |

Notes: units lost = real demand of the last 12 months that could no longer be reached if the node failed; capacity not considered (ADR 0006).

## T7. Optimisation plans

Source: `optimization_summary`; mix of real demand and synthetic supply data.

| model | purpose | status | baseline_total_cost | optimized_total_cost |
| --- | --- | --- | --- | --- |
| procurement | live | INFEASIBLE | 394,948.36 |  |
| procurement | replan | OPTIMAL | 2,545,947.66 | 2,540,973.12 |
| routing | replan | OPTIMAL | 1,987,607.48 | 1,987,607.48 |
| transfers | live | OPTIMAL | 40,329.42 | 40,329.42 |

Notes: suppliers, prices and capacities are SYNTHETIC; demand is REAL (ADR 0007).

## T8. Proposals waiting for approval

Source: `pending_proposals`; derived by NEXUS models from real and synthetic data.

| rec_type | supplier_code | product_id | to_warehouse | units | est_cost |
| --- | --- | --- | --- | --- | --- |
| purchase_order | S-132 | 1354 | WH-SYD | 322 | 28,325.92 |
| purchase_order | S-137 | 1356 | WH-BOM | 173 | 26,191.4 |
| purchase_order | S-102 | 1360 | WH-SHA | 98 | 22,143.05 |
| purchase_order | S-102 | 1360 | WH-BOM | 98 | 22,124.1 |
| purchase_order | S-113 | 1363 | WH-BOM | 184 | 19,444.68 |
| purchase_order | S-136 | 1359 | WH-BOM | 349 | 16,254.5 |
| purchase_order | S-133 | 1362 | WH-BOM | 520 | 12,146.52 |
| purchase_order | S-133 | 1362 | DC-SIN | 362 | 8,565.35 |

Showing 8 of 20 rows.

Notes: proposals only: approving one needs an authorised role (FR-F-7).

## T9. Policy: escalating critical suppliers

Source: `search_documents`; SYNTHETIC supply-side data (Phase 3).

Most relevant passages:
[S1] Supplier Risk Policy, section "4. Response": New volume to a high or critical supplier should be justified in the purchase-order approval note.
[S2] Procurement Policy, section "5. High-risk suppliers": Suppliers rated high or critical in the supplier risk policy (POL-RISK-01) are reported in every plan as a share of units, so that the cost of reducing that share can be weighed before approval.

Citations: POL-RISK-01 §4. Response; POL-PROC-01 §5. High-risk suppliers

Notes: documents are SYNTHETIC.
