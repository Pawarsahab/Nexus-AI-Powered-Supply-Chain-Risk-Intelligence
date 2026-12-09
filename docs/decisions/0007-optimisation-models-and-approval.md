# ADR 0007: Optimisation models, verification and approval (Phase 9)

Status: proposed, 2026-12-09.

## Context

Module F needs:

- supplier selection and order quantities (FR-F-1)
- inventory allocation and transfers (FR-F-2)
- route selection with lane capacity (FR-F-3)
- solver status handling and infeasibility reporting (FR-F-4)
- baseline and optimised plans side by side (FR-F-5)
- an independent check of every solution (FR-F-6)
- approval before anything is acted on (FR-F-7)

Suppliers, prices, MOQs, capacities, lanes, purchase orders and inventory are synthetic. Customer demand and list prices are real.

## Decision

1. **OR-Tools linear solver wrapper.** SCIP for the mixed-integer models and GLOP for the routing LP, both bundled with OR-Tools, with a time limit and a 0.01% MIP gap. Models are first described in a small solver-independent layer (`solver.Model`): variables, and constraints that each carry a group and a name.
2. **Three models.**
   - Purchase orders: a MILP over supplier, product, warehouse and month.
     - MOQ is modelled with binaries; supplier capacity is per month; inbound lane capacity is per month.
     - A lead-time rule allows a supplier only if its lead time is at most the primary supplier's plus 14 days.
     - The budget constraint is optional, and so is a cap on high-risk suppliers.
     - Demand is cumulative, so an early order can cover a later month, with holding cost on carried stock.
     - Expected delay cost = late rate × mean days late × 1% of unit cost per day (an assumption). It is estimated from purchase orders before the plan starts.
   - Transfers: a MILP with stock availability, a no-overfill rule, destination capacity, lane capacity, a minimum lot, and the rule that a transfer must be faster than the supplier. Uncovered deficit is penalised at list price.
   - Routing: a multi-commodity LP over the Phase 8 network. It keeps the customer's real shipping mode, has flow balance per product at each warehouse, and has lane and supplier capacities. Unmet demand is penalised at list price.
3. **Infeasibility.** A plan is returned only with status OPTIMAL or FEASIBLE. When a model is infeasible:
   - an elastic pass (slack on every constraint, minimising total slack) shows which rows break and by how much;
   - a group deletion filter finds a minimal set of conflicting constraint groups.
   - The live purchase plan is then re-solved lexicographically. First it finds the smallest shortfall in units, then the cheapest plan with that shortfall. The shortfall is reported, never hidden.
4. **Independent verification.** `verify.py` re-checks every constraint using only the input tables and the plan. It shares no code with the model builders. Baselines go through the same check, which is how the report shows that the current reorder rule breaks supplier capacity.
5. **Baselines on the same price list.**
   - Replan: the purchase orders actually placed in Jul to Sep 2017 (the last full pre-break quarter).
   - Routing: the current rules, meaning the serving warehouse, the primary supplier and the carrier mix actually used.
   - Transfers: the Phase 7 greedy candidates.
   - Live purchase orders: the primary supplier, rounded up to MOQ.
6. **Approval.** Only solved and verified live plans become rows in `analytics.optimization_recommendations`, with status `proposed`. `store.decide()` checks the user's role against `approval_roles` in the config, changes the status, and writes `app.audit_logs`. Approval records a decision; nothing is sent to an external system.

## Consequences

- Cost savings on this synthetic network are small (0.2% on the replan; data limitation L13). The useful output is the risk frontier, the capacity-aware disruption scenarios and the infeasibility diagnoses.
- The routing model assumes stock passes straight through warehouses over the window. Inventory carry-over is modelled only in the purchase-order model.
- The elastic pass may stop at its 20-second limit. Its slack is then valid but not necessarily minimal, and the report says so. The conflicting groups are exact either way.
- Phase 12 (scenario simulation) and Phase 13 (API) reuse `pipeline.procurement_case` and `routing_case`, and the approval function.
