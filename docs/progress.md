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
| 9 | Supply chain optimization | Done (approved) | `backend/app/optimization/` (OR-Tools purchase-order MILP, transfer MILP, capacity-aware routing LP, infeasibility diagnosis, independent constraint checker, approval workflow), `python scripts/optimize_supply_chain.py`, `analytics.optimization_runs` and `analytics.optimization_recommendations` (migration 0005), scenarios in `app.scenario_simulations`, `reports/phase9/optimization_report.md`, optimisation KPIs, ADR 0007 |
| 10 | Enterprise knowledge and RAG | Done (approved) | `backend/app/rag/` (synthetic document library generated from the data and configs, section chunking, BM25 over Postgres-stemmed lexemes + local LSA vectors in pgvector, role-filtered retrieval, Groq answers with citation and number checks, extractive fallback, injection filter), `python scripts/build_knowledge_base.py`, `scripts/ask.py`, `scripts/evaluate_rag.py`, `rag.documents` / `rag.chunks` / `rag.queries` (migration 0006), `documents/`, `reports/phase10/rag_report.md`, ADR 0008 |
| 11 | LangGraph multi-agent system | Done (approved) | `backend/app/agents/` (13 typed read-only tools, LangGraph orchestrator + 6 specialist agents + validation, decision and writer agents, number-and-citation check, bounded retries, approval requests, traces, executive report), `python scripts/agent.py`, `scripts/executive_report.py` (markdown + PDF), `scripts/evaluate_agents.py`, `app.agent_traces` and `app.approval_requests` (migration 0007), `reports/phase11/agent_report.md`, ADR 0009, limitation L15 |
| 12 | Alerting and scenario simulation | Done (approved) | `backend/app/alerts/` (7 rules, fingerprint deduplication, escalation and auto-resolve, priority, admin thresholds, acknowledge/resolve/escalate with audit), `backend/app/simulation/` (validated what-if specs, baseline vs plan unchanged vs re-optimised on the Phase 9 solvers, inventory impact), `backend/app/approvals.py` (role-based decisions, no self-approval), agent tools `active_alerts` and `simulate_scenario`, `scripts/run_alerts.py`, `scripts/run_scenarios.py`, `scripts/phase12_report.py`, migration 0008, `reports/phase12/phase12_report.md`, ADR 0010, limitation L16 |
| 13 | FastAPI backend integration | **Done, awaiting review** | `backend/app/main.py`, `backend/app/api/` (58 endpoints in 15 routers, deny-by-default role checks, filters, pagination, CSV), `backend/app/core/` (argon2 + JWT auth, structured errors, JSON logs, rate limits, cache), `backend/app/services/` (auth, audit, model and graph runtime), migration 0009, `scripts/create_user.py`, `scripts/export_openapi.py`, `scripts/api_benchmark.py`, `docs/api/openapi.json` and `endpoints.md`, `reports/phase13/api_benchmark.md`, ADR 0011, limitation L17 |
| 14 | Next.js frontend | Not started | |
| 15 | Testing, evaluation and monitoring | Not started | |
| 16 | Deployment and documentation | Not started | |

Progress: 13 of 16 phases (81%).

## Open decisions

- Cloud target for Phase 16 (open).
- LLM provider and budget for Phases 10 to 11: decided 2026-12-09, Groq free tier (budget zero); key in `.env` as `GROQ_API_KEY`.
- Phase 5 framing: decided in ADR 0003 (real label measured against the rule baselines, plus a separate, switchable synthetic demo label).
