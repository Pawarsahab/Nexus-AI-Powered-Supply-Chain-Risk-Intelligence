# NEXUS project progress tracker

Updated at the end of every phase. Progress is counted by phases whose deliverables are implemented and tested.

| Phase | Title | Status | Main outputs |
| --- | --- | --- | --- |
| 1 | Business requirements and product design | Done (approved) | Phase 1 requirements document (Claude Doc) |
| 2 | Dataset research and data understanding | Done (approved) | `docs/dataset_evaluation.md`, `docs/data_dictionary.md`, `reports/phase2/data_quality_report.md`, `docs/data_limitations.md`, `docs/synthetic_data_requirements.md`, profiling code and tests |
| 3 | Database design and data engineering | Done (approved) | Docker Compose Postgres 16 + pgvector, Alembic migrations, ETL (`scripts/run_etl.py`), synthetic generators, 42 data quality checks, `docs/database_schema.md`, `docs/data_lineage.md` |
| 4 | EDA and business intelligence | Done (approved) | KPI engine `backend/app/analytics/kpis.py`, analyses `pipelines/eda/`, `python scripts/run_eda.py` writes `reports/phase4/eda_report.md`, `eda_results.json` and 12 figures; limitation L12 |
| 5 | Shipment delay prediction | **Done, awaiting review** | `ml/shipment_delay/`, `python scripts/train_delay_model.py` (real and synthetic demo targets, MLflow + `ml.model_registry`, batch replay into `ml.risk_predictions`), `scripts/score_shipments.py`, `reports/phase5/delay_model_report.md`, ADR 0003 |
| 6 | Supplier risk intelligence | Not started | |
| 7 | Demand forecasting and inventory | Not started | |
| 8 | Graph analytics and logistics network | Not started | |
| 9 | Supply chain optimization | Not started | |
| 10 | Enterprise knowledge and RAG | Not started | |
| 11 | LangGraph multi-agent system | Not started | |
| 12 | Alerting and scenario simulation | Not started | |
| 13 | FastAPI backend integration | Not started | |
| 14 | Next.js frontend | Not started | |
| 15 | Testing, evaluation and monitoring | Not started | |
| 16 | Deployment and documentation | Not started | |

Progress: 5 of 16 phases (31.25%).

## Open decisions

- Cloud target for Phase 16 (open).
- LLM provider and budget for Phases 10 to 11 (open).
- Phase 5 framing: decided in ADR 0003 (real label measured against the rule baselines, plus a separate, switchable synthetic demo label).
