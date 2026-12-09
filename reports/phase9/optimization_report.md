# Phase 9: supply chain optimisation

Suppliers, prices, MOQs, capacities, lanes, purchase orders and inventory are SYNTHETIC (Phase 3). Customer demand and list prices are REAL (DataCo). Cost rates marked as assumptions in `configs/optimization.yaml` are modelling choices. Every plan below was solved with OR-Tools and then checked constraint by constraint by an independent checker (`verify.py`), which also checked the baselines.

Method version opt-1.0; solvers SCIP (MILP) and GLOP (LP).

## 1. Purchase-order replan, 2017-07-01 to 2017-10-01 (FR-F-1, FR-F-5)

The quarter's 212 purchase orders define the requirement per product, warehouse and month. The baseline is those orders as placed, priced on the same price list as the optimiser. Model: 1599 variables (1326 integer), 2236 constraints; status OPTIMAL, gap 0.0000%, 0.5 s. Verified: True. Baseline verified: True.

| measure | baseline | optimised | change |
| --- | --- | --- | --- |
| procurement cost | 2,502,657.73 | 2,497,328.04 | -5,329.69 |
| inbound transport cost | 24,838.17 | 24,756.42 | -81.75 |
| expected delay cost | 18,451.76 | 18,474.94 | +23.18 |
| holding cost (carried stock) | 0.0000 | 413.73 | +413.73 |
| total cost | 2,545,947.66 | 2,540,973.12 | -4,974.54 |
| on-time fill rate | 1 | 1 | 0 |
| units ordered | 39,630 | 39,630 | 0 |
| units left over at the end | 0.0000 | 0.0000 | 0 |
| order lines | 170 | 171 | +1 |
| average lead days | 33.35 | 33.15 | -0.2000 |
| supplier risk score (unit-weighted) | 55.12 | 55.12 | 0 |
| share from high/critical-risk suppliers | 0.6310 | 0.6261 | 0 |

Saving: 4,974.54 (0.195% of the baseline). 93.5% of the baseline units already came from the cheapest allowed supplier for their product and warehouse, and 28 supplier-month capacities are fully used in the optimised plan.

Constraint slack of the optimised plan:

| family | rows | max_utilisation | tightest | min_slack_units | binding_rows |
| --- | --- | --- | --- | --- | --- |
| supplier_capacity | 132 | 1.0000 | 1 19 2017-07 | 0.0000 | 28 |
| lane_capacity | 98 | 0.5106 | 202 2017-07 | 280.8800 | 0 |
| budget | 1 | 0.9979 |  | 5,411.4400 | 0 |

## 2. Routing with lane capacities (FR-F-3)

Real demand of the quarter (31,112 units, per product, region and shipping mode) routed from suppliers through warehouses. The customer's shipping mode is kept. Baseline = current rules (serving warehouse, primary supplier, carrier mix actually used), checked against the same capacities. Model: 5213 variables, 1942 constraints, OPTIMAL. Verified: True. Baseline verified: True.

| measure | baseline | optimised | change |
| --- | --- | --- | --- |
| service level (demand delivered) | 1 | 1 | 0 |
| unmet units | 0.0000 | 0.0000 | 0 |
| procurement cost | 1,921,149.54 | 1,921,149.54 | 0 |
| transport cost | 66,457.94 | 66,457.94 | 0 |
| total cost | 1,987,607.48 | 1,987,607.48 | 0 |
| days per delivered unit | 36.78 | 36.78 | 0 |
| lanes used | 69 | 69 | 0 |

Optimised minus baseline total cost: 0.00. Every outbound lane within a region and shipping mode has the same cost per unit, so carrier choice cannot save money there. No lane or supplier capacity is binding at this volume.

| family | rows | max_utilisation | tightest | min_slack_units | binding_rows |
| --- | --- | --- | --- | --- | --- |
| lane_capacity | 69 | 0.6170 | 701 | 474.0000 | 0 |
| supplier_capacity | 55 | 0.7342 | 15 627 | 22.9200 | 0 |

![routing](figures/02_routing_scenarios.png)

## 3. Live purchase-order proposals at 2018-01-29 (FR-F-1, FR-F-4, FR-F-7)

Requirement per reorder pair from the Phase 7 policy: up to the reorder point now (urgent, this month's supplier capacity) and 4 weeks of forecast demand next month.

The plan that meets every requirement is **INFEASIBLE**, so no such plan is proposed.

The model is infeasible because these constraint groups cannot all hold together: demand, supplier_capacity. Removing any one of them makes it feasible.

Constraints that needed slack in the elastic pass (total slack 178.0):

| group | name | below_lower_by | above_upper_by |
| --- | --- | --- | --- |
| demand | p1362 w11 2018-01 | 93.00 | 0.00 |
| demand | p1362 w12 2018-01 | 85.00 | 0.00 |

The proposal comes from a second model that allows shortfall: first the smallest shortfall in units, then the cheapest plan with it. Minimum shortfall: 178 units (list value 7,075.50).

Status OPTIMAL; verified True. The baseline rule (primary supplier, rounded up to MOQ) was checked too: 2 violations, e.g. supplier_capacity s33 p1362 2018-01 (1,387 > 920); supplier_capacity s33 p1362 2018-02 (1,156 > 920).

| measure | baseline | optimised | change |
| --- | --- | --- | --- |
| procurement cost | 384,998.34 | 175,705.30 | -209,293.04 |
| inbound transport cost | 4,774.55 | 2,711.06 | -2,063.49 |
| expected delay cost | 502.42 | 126.13 | -376.29 |
| holding cost (carried stock) | 4,673.05 | 2,037.23 | -2,635.82 |
| total cost | 394,948.36 | 180,579.73 | -214,368.63 |
| on-time fill rate | 1 | 0.9169 | -0.0831 |
| units ordered | 6,345 | 3,372 | -2,973 |
| units left over at the end | 4,202 | 1,407 | -2,795 |
| order lines | 24 | 13 | -11 |
| average lead days | 41.81 | 41.11 | -0.7000 |
| supplier risk score (unit-weighted) | 54.39 | 57.44 | +3.05 |
| share from high/critical-risk suppliers | 0.8522 | 0.9454 | +0.0932 |

Proposals stored for approval: 13 purchase-order lines.

| supplier_id | product_id | warehouse_id | route_id | month | units |
| --- | --- | --- | --- | --- | --- |
| 32 | 1354 | 12 | 461 | 2018-01 | 322 |
| 37 | 1356 | 13 | 486 | 2018-01 | 173 |
| 36 | 1359 | 13 | 482 | 2018-01 | 349 |
| 2 | 1360 | 11 | 26 | 2018-01 | 98 |
| 2 | 1360 | 13 | 28 | 2018-01 | 98 |
| 28 | 1361 | 12 | 417 | 2018-01 | 203 |
| 28 | 1361 | 13 | 418 | 2018-01 | 196 |
| 33 | 1362 | 10 | 463 | 2018-01 | 362 |
| 33 | 1362 | 11 | 464 | 2018-02 | 289 |
| 33 | 1362 | 12 | 465 | 2018-02 | 289 |
| 33 | 1362 | 13 | 466 | 2018-01 | 520 |
| 33 | 1362 | 13 | 466 | 2018-02 | 289 |
| 13 | 1363 | 13 | 193 | 2018-01 | 184 |

## 4. Live transfers between warehouses (FR-F-2)

Baseline = the Phase 7 greedy candidates (cheapest lane first). The optimiser covers the same deficits with stock availability, destination capacity, lane capacity, a minimum lot and the faster-than-supplier rule.

Status OPTIMAL; verified True; baseline verified True.

| measure | baseline | optimised | change |
| --- | --- | --- | --- |
| transfers | 7 | 7 | 0 |
| units moved | 319 | 319 | 0 |
| transfer cost | 435.87 | 435.87 | 0 |
| deficit units | 1,461 | 1,461 | 0 |
| deficit covered | 319 | 319 | 0 |
| coverage | 0.2183 | 0.2183 | 0 |
| uncovered deficit at list price | 39,893.55 | 39,893.55 | 0 |
| average transit days | 18.09 | 18.09 | 0 |

| family | rows | max_utilisation | tightest | min_slack_units | binding_rows |
| --- | --- | --- | --- | --- | --- |
| stock_availability | 6 | 1.0000 | 1361 10 | 0.0000 | 1 |
| warehouse_capacity | 3 | 0.0406 | 13 | 4,458.0000 | 0 |
| lane_capacity | 3 | 0.0109 | 507 | 19,783.0000 | 0 |

## 5. Risk frontier

The cost-optimal plan buys 62.6% of units from suppliers that Phase 6 rated high or critical at the start of the quarter. Capping that share:

| cap on high-risk share | status | total cost | extra vs optimal % | risk score | conflicting constraints |
| --- | --- | --- | --- | --- | --- |
| 0.60 | OPTIMAL | 2,543,913.94 | 0.12 | 54.40 |  |
| 0.55 | OPTIMAL | 2,549,430.49 | 0.33 | 52.94 |  |
| 0.50 | OPTIMAL | 2,555,723.06 | 0.58 | 51.49 |  |
| 0.45 | OPTIMAL | 2,563,052.67 | 0.87 | 50.08 |  |
| 0.40 | OPTIMAL | 2,575,052.05 | 1.34 | 48.62 |  |
| 0.35 | OPTIMAL | 2,639,557.13 | 3.88 | 47.16 |  |
| 0.30 | OPTIMAL | 2,882,855.33 | 13.45 | 44.50 |  |
| 0.25 | INFEASIBLE |  |  |  | demand, lead_time, moq, risk_cap, supplier_capacity |
| 0.20 | INFEASIBLE |  |  |  | demand, risk_cap, supplier_capacity |

![frontier](figures/01_risk_frontier.png)

## 6. Scenarios

| scenario | model | status | verified | total cost | service / fill | conflicting constraints |
| --- | --- | --- | --- | --- | --- | --- |
| lead-time rule 7 days | procurement | OPTIMAL | True | 2,541,166.8000 | 1.0000 |  |
| budget 10% below the optimised plan | procurement | INFEASIBLE | False |  |  | budget, demand |
| lose the largest supplier in the optimised plan | procurement | INFEASIBLE | False |  |  | demand |
| cap high/critical-risk suppliers at 10% of units | procurement | INFEASIBLE | False |  |  | demand, risk_cap, supplier_capacity |
| no delay cost | procurement | OPTIMAL | True | 2,522,498.1900 | 1.0000 |  |
| delay cost 5% per day | procurement | OPTIMAL | True | 2,614,725.7200 | 1.0000 |  |
| lose carrier CR-OCEAN (capacity-aware) | routing | OPTIMAL | True | 1,665,879.2300 | 0.6635 |  |
| demand +20% | routing | OPTIMAL | True | 2,385,128.9800 | 1.0000 |  |
| fastest routes | routing | OPTIMAL | True | 2,065,836.7400 | 1.0000 |  |

**budget 10% below the optimised plan**: The model is infeasible because these constraint groups cannot all hold together: budget, demand. Removing any one of them makes it feasible.

**lose the largest supplier in the optimised plan**: The demand constraints cannot be met even with every other constraint removed: some rows have no variable that can satisfy them (for example a requirement with no remaining supplier).

**lose the largest supplier in the optimised plan**: products left with no supplier: 627.

**cap high/critical-risk suppliers at 10% of units**: The model is infeasible because these constraint groups cannot all hold together: demand, risk_cap, supplier_capacity. Removing any one of them makes it feasible.

**lose carrier CR-OCEAN (capacity-aware)**: 10,469 units unmet with lane capacities, 9,103 of them unreachable even with unlimited capacity (29.3% of the quarter's demand; Phase 8 measured reachability over a 12-month window, so its share differs). The rest is demand that the remaining lanes could reach but not carry.

## 7. Approval (FR-F-7)

Recommendations are stored as `proposed` in `analytics.optimization_recommendations`. `backend.app.optimization.store.decide()` approves or rejects them only for a user whose role is allowed ({"purchase_order": ["procurement_manager", "admin"], "transfer": ["inventory_planner", "logistics_manager", "admin"], "route": ["logistics_manager", "admin"]}), and writes each decision to `app.audit_logs`. Nothing is sent to an external system.

Stored: 14 runs, 20 proposals, 10 scenarios.
