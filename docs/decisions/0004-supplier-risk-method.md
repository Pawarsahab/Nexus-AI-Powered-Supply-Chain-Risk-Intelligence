# ADR 0004: Supplier risk scoring method (Phase 6)

Status: accepted, 2026-12-08.

## Context

Module C needs a reliability score and a risk score per supplier (FR-C-2, FR-C-3), a deterioration flag (FR-C-4), and a backtest that decides whether the scores may be called predictive (FR-C-5, FR-C-8). All supplier data is synthetic (Phase 3). Purchase-order counts per supplier are small (median about 94 over three years, a few per month), so a trained model would overfit.

## Decision

1. **Transparent weighted scores, not a trained model.** Weights, bounds and thresholds live in `configs/supplier_risk.yaml` so the UI can show them. Reliability is a weighted mean of KPI goodness, with each KPI mapped between fixed worst and best bounds. Risk combines three parts: unreliability, dependency (spend share or sole sourcing) and exposure (lead time and country concentration).
2. **As-of scoring.** A score dated *t* reads only purchase orders whose outcome was known before *t*: received before *t*, or overdue and still open. Scores are computed monthly, so the history can be backtested and charted. A unit test checks that removing all information after *t* leaves the score unchanged.
3. **Shrinkage** towards the all-supplier rate with 10 pseudo-observations. This stops a supplier with two purchase orders from looking perfect or terrible. Rows with few known purchase orders carry `confidence: low`.
4. **Labels per score (FR-C-8).** A score is labelled `backtested` only if its mean Spearman correlation with next-quarter lateness is at least 0.2, with a one-sided p-value of at most 0.05, over non-overlapping quarters. Otherwise it is labelled `heuristic`. The risk score mixes in impact (dependency and exposure), so it is expected to stay heuristic as a predictor of lateness. That is by design: risk means likelihood times impact.
5. **Synthetic truth** (`synthetic_truth.supplier_profiles`) is read only by the backtest, as an upper-bound reference and to check deterioration detection. Scoring never reads it.

## Consequences

- The scores are explainable and stable. Changing a weight is a config change, and the method version (`srs-1.0`) is stored with every row.
- Running the ETL again clears `analytics.supplier_risk_scores`. Run `python scripts/score_suppliers.py` afterwards.
