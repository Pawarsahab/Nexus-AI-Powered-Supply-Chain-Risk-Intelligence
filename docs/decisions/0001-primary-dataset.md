# ADR 0001: DataCo as the primary dataset, synthetic supply-side data

- Status: proposed (Phase 2), pending the project owner's approval
- Date: 2026-12-07

## Context

NEXUS needs orders, shipments with promised and actual timing, products, customers and demand history, plus suppliers, warehouses, carriers, inventory and costs. No single public dataset covers both sides. The brief forbids blindly combining unrelated datasets.

## Decision

Use DataCo Smart Supply Chain (Mendeley Data v5, CC BY 4.0) as the only real dataset in the MVP. Generate supply-side tables synthetically, anchored to DataCo demand, as specified in `docs/synthetic_data_requirements.md`. Do not merge Olist or USAID SCMS rows into the model.

## Alternatives considered

- Olist as primary: real sellers, but a marketplace with no inventory, Brazil only, non-commercial licence, Kaggle login needed.
- DataCo + Olist merged: no shared keys, products or customers; any join would be fabricated.
- USAID SCMS for vendors and freight: official host unreachable on 2026-12-07; different business and period.

## Consequences

- Reproducible, credential-free download with hash pinning.
- Module C, inventory parts of E, F and I run on synthetic operational data and are labelled so.
- Module B is limited by limitation L1 (late flag mostly determined by shipping mode); Phase 5 must report lift over a mode-only baseline.
