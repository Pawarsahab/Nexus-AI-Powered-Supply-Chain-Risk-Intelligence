# NEXUS project progress tracker

Updated at the end of every phase. Progress is counted by phases whose deliverables are implemented and tested.

| Phase | Title | Status | Main outputs |
| --- | --- | --- | --- |
| 1 | Business requirements and product design | Done (approved) | Phase 1 requirements document (Claude Doc) |
| 2 | Dataset research and data understanding | Done (approved) | `docs/dataset_evaluation.md`, `docs/data_dictionary.md`, `reports/phase2/data_quality_report.md`, `docs/data_limitations.md`, `docs/synthetic_data_requirements.md`, profiling code and tests |
| 3 | Database design and data engineering | Done (approved) | Docker Compose Postgres 16 + pgvector, Alembic migrations, ETL (`scripts/run_etl.py`), synthetic generators, 42 data quality checks, `docs/database_schema.md`, `docs/data_lineage.md` |
| 4 | EDA and business intelligence | Done (approved) | KPI engine `backend/app/analytics/kpis.py`, analyses `pipelines/eda/`, `python scripts/run_eda.py` writes `reports/phase4/eda_report.md`, `eda_results.json` and 12 figures; limitation L12 |
| 5 | Shipment delay prediction | Done (approved) | `ml/shipment_delay/`, `python scripts/train_delay_model.py` (real and synthetic demo targets, MLflow + `ml.model_registry`, batch replay into `ml.risk_predictions`), `scripts/score_shipments.py`, `reports/phase5/delay_model_report.md`, ADR 0003 |
| 6 | Supplier risk intelligence | Done (approved) | `backend/app/analytics/supplier_risk.py`, `ml/supplier_risk/`, `python scripts/score_suppliers.py` (monthly as-of scores in `analytics.supplier_risk_scores`, backtest, deterioration check), `reports/phase6/supplier_risk_report.md`, supplier risk index KPI, ADR 0004 |
| 7 | Demand forecasting and inventory | Done (approved) | `ml/demand_forecasting/`, `python scripts/forecast_demand.py` (rolling-origin backtest, model per series group, live forecasts in `ml.inventory_forecasts`, policies in `analytics.inventory_policy`, transfer candidates in `analytics.redistribution_candidates`), migration 0003, `reports/phase7/demand_forecast_report.md`, forecast accuracy and stockout risk KPIs, ADR 0005 |
| 8 | Graph analytics and logistics network | Done (approved) | `backend/app/graph/` (NetworkX graph, paths, centrality, single points of failure, disruption impact, concentration), `python scripts/analyse_network.py`, `analytics.network_node_metrics` (migration 0004), `reports/phase8/network_report.md`, `network.html` (filterable view), `network.json`, network KPIs, ADR 0006 |
| 9 | Supply chain optimization | **Done, awaiting review** | `backend/app/optimization/` (OR-Tools purchase-order MILP, transfer MILP, capacity-aware routing LP, infeasibility diagnosis, independent constraint checker, approval workflow), `python scripts/optimize_supply_chain.py`, `analytics.optimization_runs` and `analytics.optimization_recommendations` (migration 0005), scenarios in `app.scenario_simulations`, `reports/phase9/optimization_report.md`, optimisation KPIs, ADR 0007 |
| 10 | Enterprise knowledge and RAG | Not started | |
| 11 | LangGraph multi-agent system | Not started | |
| 12 | Alerting and scenario simulation | Not started | |
| 13 | FastAPI backend integration | Not started | |
| 14 | Next.js frontend | Not started | |
| 15 | Testing, evaluation and monitoring | Not started | |
| 16 | Deployment and documentation | Not started | |

Progress: 9 of 16 phases (56%).

## Open decisions

- Cloud target for Phase 16 (open).
- LLM provider and budget for Phases 10 to 11 (open).
- Phase 5 framing: decided in ADR 0003 (real label measured against the rule baselines, plus a separate, switchable synthetic demo label).
