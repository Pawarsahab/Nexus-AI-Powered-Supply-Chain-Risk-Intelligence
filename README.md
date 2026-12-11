# NEXUS Supply Chain Intelligence

**Predict Risks. Optimize Operations. Make Smarter Decisions.**

NEXUS is an AI-powered supply chain risk intelligence platform: delay prediction, supplier risk, demand and inventory forecasting, network analytics, optimization, scenario simulation and an evidence-backed AI analyst. Every number comes from SQL, statistics, ML or a solver; the LLM only explains.

> Status: **Phase 15 of 16 (testing, evaluation and monitoring)**. See `docs/progress.md`.

## Repository layout

```
backend/        FastAPI app (from Phase 3/13): api, core, database, schemas, services,
                models, analytics, agents, graph, optimization, simulation, alerts, rag, jobs
frontend/       Next.js app: 14 pages over the API (see frontend/README.md)
data/           raw/ (public, downloaded), staging/, processed/, synthetic/  -- not committed
pipelines/      profiling (Phase 2), etl (Phase 3), eda (Phase 4)
ml/             shipment_delay, supplier_risk, demand_forecasting, evaluation, monitoring
scripts/        command-line entry points
configs/        dataset sources, data dictionary metadata, later model/synthetic configs
reports/        generated reports (reports/phase2, phase4, etl)
docs/           requirements, data docs, decisions (ADRs), progress tracker
tests/          tests for pipelines and scripts
notebooks/      exploratory notebooks (Phase 4)
documents/      synthetic policy and contract documents (Phase 10)
docker/         Dockerfiles (Phase 3 onwards)
```

## Phase 2 quick start (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-data.txt
python scripts/download_data.py dataco
python scripts/profile_dataco.py
python -m pytest
```

Outputs: `reports/phase2/data_quality_report.md`, `reports/phase2/dataco_profile.json`, `docs/data_dictionary.md`.

## Phase 3: database and ETL (Windows PowerShell)

```powershell
copy .env.example .env        # then set POSTGRES_PASSWORD
docker compose up -d          # PostgreSQL 16 + pgvector on 127.0.0.1:5433
alembic -c backend/alembic.ini upgrade head
python scripts/run_etl.py     # about 90 s: raw -> staging -> core -> synthetic -> 42 checks
python scripts/generate_db_docs.py
python -m pytest
```

Outputs: loaded database, `data/synthetic/*.csv`, `reports/etl/last_run_summary.json`, JSON logs in `reports/etl/`, `docs/database_schema.md`.

## Phase 4: EDA and business KPIs (Windows PowerShell)

```powershell
pip install -r requirements-data.txt   # adds matplotlib and statsmodels
python scripts/run_eda.py              # about 15 s, needs the loaded database
python -m pytest
```

Outputs: `reports/phase4/eda_report.md` (findings, KPI table, statistics), `reports/phase4/eda_results.json`, `reports/phase4/figures/*.png`. KPI definitions live in `backend/app/analytics/kpis.py` and are reused by the API in Phase 13.

## Phase 5: shipment delay prediction (Windows PowerShell)

```powershell
pip install -r requirements-data.txt          # adds scikit-learn, LightGBM, SHAP, MLflow
python scripts/train_delay_model.py           # about 1-2 min: real + synthetic demo models, registry, replay batch
python scripts/score_shipments.py --shipment 65001
python scripts/score_shipments.py --from 2018-01-01 --to 2018-02-01
python -m pytest
```

Outputs: `reports/phase5/delay_model_report.md`, `delay_model_metrics.json` and figures; model files in `artifacts/models/` and MLflow runs in `mlruns/` (both git-ignored); rows in `ml.model_registry` and `ml.risk_predictions`. Browse runs with `mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db` if the full `mlflow` package is installed. Running the ETL again empties `ml.risk_predictions`; rerun the scoring afterwards.

## Phase 6: supplier risk intelligence (Windows PowerShell)

```powershell
python scripts/score_suppliers.py     # about 15 s: monthly scores, backtest, deterioration check, report
python -m pytest
```

Outputs: rows in `analytics.supplier_risk_scores` (method `srs-1.0`), `reports/phase6/supplier_risk_report.md`, `supplier_risk_results.json` and figures. Weights and thresholds: `configs/supplier_risk.yaml`. Running the ETL again clears the scores; rerun this script afterwards.

## Phase 7: demand forecasting and inventory (Windows PowerShell)

```powershell
alembic -c backend/alembic.ini upgrade head   # adds analytics.inventory_policy and redistribution_candidates (0003)
python scripts/forecast_demand.py             # about 75 s: backtest, model selection, live forecast, policies, report
python -m pytest
```

Outputs: `ml.inventory_forecasts` (model `demand_forecast`, production version in `ml.model_registry` and MLflow), `analytics.inventory_policy`, `analytics.redistribution_candidates`, `reports/phase7/demand_forecast_report.md`, `demand_forecast_results.json` and figures. Settings: `configs/demand_forecast.yaml`. Running the ETL again clears these tables; rerun this script afterwards.

## Phase 8: graph analytics and logistics network (Windows PowerShell)

```powershell
alembic -c backend/alembic.ini upgrade head   # adds analytics.network_node_metrics (0004)
python scripts/analyse_network.py             # about 25 s: graph, centrality, disruption impact, report
python -m pytest
```

Outputs: `analytics.network_node_metrics`, `reports/phase8/network_report.md`, `network_results.json`, `network.json` (node-link export) and `network.html` (open in a browser: filter node types and lanes, colour by criticality or risk, click a node to highlight its lanes). Settings: `configs/network.yaml`. Running the ETL again clears the metrics; rerun this script afterwards.

## Phase 9: supply chain optimisation (Windows PowerShell)

```powershell
pip install -r requirements-data.txt          # adds ortools
alembic -c backend/alembic.ini upgrade head   # adds analytics.optimization_runs and optimization_recommendations (0005)
python scripts/optimize_supply_chain.py       # about 70 s: replan, routing, live proposals, scenarios, report
python -m pytest
```

Outputs: `reports/phase9/optimization_report.md`, `optimization_results.json` and figures; runs in `analytics.optimization_runs`; live purchase-order and transfer proposals (status `proposed`) in `analytics.optimization_recommendations`; scenarios in `app.scenario_simulations`. Approve or reject proposals with `backend.app.optimization.store.decide()` as a user whose role is allowed in `configs/optimization.yaml`; each decision is written to `app.audit_logs`. Settings and cost assumptions: `configs/optimization.yaml`. Needs Phases 6 and 7 to have run first. Running the ETL again clears runs, proposals and scenarios.

## Phase 10: enterprise knowledge and RAG (Windows PowerShell)

```powershell
alembic -c backend/alembic.ini upgrade head   # adds the rag schema (0006)
python scripts/build_knowledge_base.py        # about 5 s: writes documents/*.md and loads rag.documents / rag.chunks
python scripts/ask.py --role procurement_manager "What is the MOQ for product 502 from supplier S-115?"
python scripts/evaluate_rag.py                # retrieval evaluation (about 20 s); add --answers 40 to also test Groq answers
python -m pytest
```

Answers use Groq (`GROQ_API_KEY` in `.env`, free tier). Without a key, `ask.py` quotes the best passages with citations. Every document is SYNTHETIC and generated from the database and configs, so rebuild the library after rerunning the ETL. Roles decide which documents can be read (`configs/rag.yaml`). Outputs: `reports/phase10/rag_report.md`, `rag_results.json`, figures; every question is logged in `rag.queries`.

## Phase 11: LangGraph multi-agent system (Windows PowerShell)

```powershell
pip install -r requirements-data.txt          # adds langgraph and fpdf2
alembic -c backend/alembic.ini upgrade head   # adds app.agent_traces and app.approval_requests (0007)
python scripts/agent.py --role procurement_manager "Which suppliers are critical risk and what should we do?"
python scripts/agent.py --no-llm --trace "Forecast demand for Lawn mower at WH-SYD"
python scripts/executive_report.py            # reports/phase11/executive_risk_report.md and .pdf
python scripts/evaluate_agents.py             # rules-only run plus a Groq run (about 20 min, paced); --rules-only takes seconds
python -m pytest
```

Agents only call the 13 registered, typed, read-only tools in `backend/app/agents/tools.py`; the LLM never writes SQL. Every figure in an LLM answer must match a tool result and cite it as [T#], otherwise the answer is rewritten once and then replaced by a template answer built from the tool tables. Retries are bounded (2 per tool, 12 tool calls per question). When a question asks for action and the role allows it, the decision agent files pending rows in `app.approval_requests`; nothing else is written. Every run is stored in `app.agent_traces`. Without `GROQ_API_KEY` the agents use rules and template answers.

## Phase 12: alerting and scenario simulation (Windows PowerShell)

```powershell
alembic -c backend/alembic.ini upgrade head   # alert history, runs, admin thresholds, scenario columns (0008)
python scripts/run_alerts.py --replay --reset  # four weekly runs in January 2018 (deduplication and auto-resolve)
python scripts/run_alerts.py --as-of 2018-01-29
python scripts/run_scenarios.py               # the 7 templates in configs/scenarios.yaml (about 1-2 minutes)
python scripts/run_scenarios.py --spec '{"name": "S-128 out", "shocks": [{"type": "supplier_unavailable", "supplier": "S-128"}]}'
python scripts/phase12_report.py              # reports/phase12/phase12_report.md, .json and figures
python scripts/agent.py --no-llm "What if demand increases by 20%?"
python -m pytest
```

Seven alert rules (`backend/app/alerts/rules.py`) read only data before the as-of date and store their evidence with the thresholds used. One unresolved alert per fingerprint (type + entity + condition): a repeat updates it, an escalation reopens an acknowledged alert, and an alert closes itself after two runs without its condition. Thresholds come from `configs/alerts.yaml` and admin overrides in `app.alert_settings`; acknowledging, resolving and threshold changes check roles and are audited. Scenarios (`backend/app/simulation/`) re-use the Phase 9 solvers and report baseline, plan unchanged and re-optimised for cost, delivery time, service, inventory, supplier dependency and risk. A verified plan or an alert can be sent to `app.approval_requests`; `backend/app/approvals.py` decides requests by role and refuses self-approval.

## Phase 13: FastAPI backend (Windows PowerShell)

```powershell
pip install -r backend/requirements.txt
alembic -c backend/alembic.ini upgrade head          # login columns and refresh tokens (0009)
# put NEXUS_JWT_SECRET in .env first (see .env.example for how to generate one)
python scripts/create_user.py --email you@example.com --role admin --name "Your Name"   # hidden password prompt; a password window in Git Bash or ISE
python -m uvicorn backend.app.main:app --port 8001   # Swagger UI at http://127.0.0.1:8001/docs
python scripts/export_openapi.py                      # docs/api/openapi.json and docs/api/endpoints.md
python scripts/api_benchmark.py --repeats 20          # reports/phase13/api_benchmark.md
python -m pytest
```

71 endpoints under `/api/v1` (`docs/api/endpoints.md`) wrap the Phase 4-12 services: KPIs, shipments and live delay scores, suppliers, forecasts and inventory, the network graph, optimisation runs and decisions, document questions, the multi-agent analyst and its traces, the executive report, alerts, scenarios, approvals, models, users and the audit log. Login gives a 15-minute access token and a rotating refresh token; every route declares its roles and the app will not start if one does not. Lists share one envelope with pagination, whitelisted sorting, search, CSV export, the filters applied and ignored, the data origin and the as-of date. Decisions in ADR 0011.

## Phase 14: web interface (Windows PowerShell)

Terminal 1, from the repository root (Docker must be running):

```powershell
docker compose up -d
.venv\Scripts\python.exe -m uvicorn backend.app.main:app --port 8001
```

Terminal 2:

```powershell
cd frontend
npm install
npm run build
npm start                     # http://localhost:3001, log in with your NEXUS account
```

Pages: overview, shipments, suppliers, network, forecasting, inventory, optimization, scenarios, AI analyst, alerts, approvals, models and settings. Every page reads from the API and names the source of its data. Checks: `npm run typecheck`, `npm run lint`, `npm test`, `npm run e2e`. Decisions in ADR 0012.

## Phase 15: testing, evaluation and monitoring (Windows PowerShell)

Read `reports/phase15/evaluation_report.md` for the results. The Models page shows model health, and the Monitoring page
(admin, analyst, data scientist) shows the analyst's use of Groq, response times and the last test results.

```powershell
pip install -r requirements-dev.txt
alembic -c backend/alembic.ini upgrade head            # migration 0010
python scripts/check.py --quick                        # lint, types, requirements: about 2 minutes
python scripts/check.py                                # everything except the browser tests: about 10 minutes
python scripts/monitor_models.py                       # data and model drift, about 30 s
python scripts/load_test.py                            # starts its own API on port 8011, about 3 minutes
python scripts/evaluate_agents_independent.py          # 74 questions to Groq, about 30 minutes, most of a day's free quota
python scripts/evaluate_rag_independent.py --answers   # 30 document questions to Groq, about 8 minutes
python scripts/evaluation_report.py                    # rebuilds the report from the stored results
```

`docs/requirements_traceability.md` lists every Phase 1 requirement with the tests that check it. Limits for drift and for
tokens per question are in `configs/monitoring.yaml`.

## Data

Primary dataset: DataCo SMART SUPPLY CHAIN FOR BIG DATA ANALYSIS (Constante, Silva, Pereira, 2019), Mendeley Data V5, doi:10.17632/8gx2fvg2k6.5, licensed CC BY 4.0. NEXUS modifies it (renaming, cleaning, dropping personal fields) and adds clearly labelled synthetic supply-side data. Real, synthetic and derived data are always kept apart and labelled.

Data docs: `docs/data_lineage.md`, `docs/database_schema.md`, `docs/dataset_evaluation.md`, `docs/data_download.md`, `docs/data_dictionary.md`, `docs/data_limitations.md`, `docs/synthetic_data_requirements.md`.
