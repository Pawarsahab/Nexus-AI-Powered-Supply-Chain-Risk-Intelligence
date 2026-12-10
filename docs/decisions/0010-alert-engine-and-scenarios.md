# ADR 0010: Alert engine and what-if simulation (Phase 12)

Status: accepted, 2026-12-10. Requirements: FR-H-1 to FR-H-5, FR-I-1 to FR-I-3.

## Context

Phases 5 to 9 produce scores, forecasts, policies and optimal plans, but nothing tells a person when something
needs attention, and the Phase 9 scenarios were fixed runs inside the optimiser. Phase 12 adds an alert engine
and a what-if module that any caller (the agents now, the API in Phase 13) can use.

## Decisions

1. **Seven rules, each reading only data dated before its as-of date.** Shipment delay (the Phase 5 model's
   scores on in-flight shipments, grouped by warehouse and mode), supplier deterioration (Phase 6 trend flag or a
   risk-score rise), demand spike (last full week against the post-break weeks, ratio and z-score), stockout risk
   (Phase 7 policy), warehouse capacity (on hand plus on order against capacity), route disruption (a lane's
   recent late rate against its own history, one-sided two-proportion test with Benjamini-Hochberg across lanes)
   and supplier concentration (sole-source products weighted by real demand value). Every alert's evidence holds
   the observed values, the thresholds used and the data origin.
2. **Deduplication by fingerprint = type + entity + firing condition.** Severity is not part of it, so an alert
   that gets worse is the same alert. A partial unique index allows one unresolved alert per fingerprint; a
   repeat sighting updates it (evidence, severity, priority, occurrences). Re-running the same date is a no-op,
   and a run dated before an alert's last sighting does not touch it.
3. **Escalation reopens; clearing needs two missed runs.** An acknowledged alert whose severity rises goes back
   to open. An alert closes itself only after its condition is absent in two consecutive later runs (counted by
   as-of date in `app.alert_runs`), so a value at a threshold does not open and close every week. A rule that
   errors is recorded and its alerts are left alone.
4. **Priority = 10 x severity rank + log10(1 + money at risk)**, capped so severity always dominates. Money at
   risk is the order value, spend, excess demand value, expected lost revenue or sole-source sales of the alert.
5. **Thresholds live in `configs/alerts.yaml`; admins override them in `app.alert_settings`** through a function
   that checks the role, ranges and severity order, and audits the change (FR-H-4). Acknowledge and resolve
   check the alert type's roles, need a note to resolve, and write `app.alert_events` and `app.audit_logs`.
6. **Scenarios reuse the Phase 9 models and are shown three ways (FR-I-3):** baseline (the optimised plan),
   plan unchanged (the same plan under the shock; lost supply removes downstream volume in proportion) and
   re-optimised (the solver re-run, then the Phase 9 independent verifier). Procurement and routing run on the
   replan quarter; inventory risk is recomputed for the live position with one normal approximation for both
   columns. A null shock reproduces the baseline exactly (tested).
7. **Requests are validated before any model runs.** A pydantic spec with bounded percentages and days, code
   patterns, at most five shocks; unknown suppliers, lanes and carriers are refused. Results are stored with a
   hash of the shocks and method version, so the same question returns the stored answer.
8. **People decide.** A verified re-optimised plan can be sent to `app.approval_requests` (review_scenario_plan),
   and an alert can be escalated there (review_alert). `backend/app/approvals.py` decides any request type by the
   roles in `configs/approvals.yaml`, refuses self-approval and audits the decision. Approving records a
   judgement; it changes no operational table.
9. **Agents get two tools**: `active_alerts` (read) and `simulate_scenario` (one shock; stores an analysis
   record, never an operational row). The rule-based planner reads the five master-prompt what-if questions.

## Consequences

- Alerts and scenarios are deterministic and reproducible from the database and configs.
- Supply-side numbers are synthetic, so they show the method, not a real network (ADR 0007, L16).
- A full template run takes about a minute; the agents reuse stored results.
