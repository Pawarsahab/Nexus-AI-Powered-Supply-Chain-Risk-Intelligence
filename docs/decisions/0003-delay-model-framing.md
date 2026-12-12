# ADR 0003: Shipment delay model framing (Phase 5)

Status: accepted, 2026-12-08 (the project owner asked to start Phase 5 without choosing an option; the recommended option was applied).

## Context

Phase 2 and Phase 4 showed that DataCo's late flag is set by rules: shipping mode decides most of it (L1), and for Same Day a 12:00 order cut-off decides the rest (L12). Within Second and Standard Class, no order-time feature is associated with lateness. A model trained on the real label cannot learn much beyond these rules, yet the platform needs per-shipment probabilities, drivers and interventions for the demo, the alerts and the agents.

## Decision

1. The production delay model `shipment_delay` is trained on the **real** label only and measured against three rule baselines on a time-based test period (July 2017 to January 2018). Its lift is reported, with paired bootstrap intervals.
2. A separate model, `shipment_delay_demo`, is trained on a **synthetic demo label**: the real transit days plus a generated extra delay driven by carrier, route distance, previous-week route utilisation and peak season (`configs/delay_model.yaml`, `demo_target`). It has its own registry name, its own metrics and its own MLflow experiment, and it is never mixed into the metrics of the real label. Set `demo_target.enabled: false` to remove it.
3. A model is promoted to production only if it is no worse than the shipping mode + Same Day cut-off rule on test ROC-AUC (tolerance 0.005) and Brier score (tolerance 0.002), and no worse than the current production version.
4. Thresholds and calibration are chosen on validation only. The operating threshold maximises validation accuracy (F1 flags almost every shipment when 57% are late), and the medium risk band starts at that threshold.

## Consequences

- The real model matches the rule rather than beating it, and the report says so. It is still useful because it gives calibrated probabilities, SHAP drivers and interventions per shipment.
- Dashboards and agents must show which model a prediction came from. `ml.risk_predictions.model_id` links each prediction to its registry entry, whose `metrics.target` is `real` or `demo`.
