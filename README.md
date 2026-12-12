# NEXUS: AI-powered supply chain risk intelligence

**Predict risks. Optimize operations. Make smarter decisions.**

NEXUS shows which shipments are likely to be late, which suppliers are getting worse and where stock will run out, works out
what a disruption would cost, and proposes a better plan for a person to approve. An AI analyst answers questions in plain
language and shows the evidence. Every number comes from SQL, statistics, a trained model or a solver; the language model only
explains.

![Overview page](docs/images/overview.png)

## What it does

| Module | What you get | Method |
| --- | --- | --- |
| Shipments | Probability of delay for each shipment, the reasons, and what to do | Logistic regression (chosen over random forest and LightGBM), SHAP |
| Suppliers | Monthly risk score, trend, alternatives | Weighted indicators, backtested |
| Demand and inventory | Forecasts with ranges, safety stock, stockout risk | Rolling backtest, best method per product group |
| Network | Weak points, alternative routes, effect of losing a node | NetworkX |
| Optimization | Purchase, transfer and routing plans, checked by separate code | OR-Tools |
| Scenarios | Cost, service and risk of a what-if, before and after replanning | The same solvers |
| AI analyst | Answers with evidence, document search with citations, PDF report | LangGraph, pgvector, Groq (optional) |
| Alerts and approvals | Ranked alerts, decisions by role, full audit log | Seven rules, human approval |

[![Scenario page](docs/images/scenarios.png)](docs/demo_scenarios.md)

## Start it

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and Python 3 (only to create the settings file),
about 6 GB of disk and an internet connection.

```powershell
git clone https://github.com/Pawarsahab/Nexus-AI-Powered-Supply-Chain-Risk-Intelligence.git nexus
cd nexus
python scripts/init_env.py
docker compose up -d --build
docker compose run --rm api python scripts/create_user.py --email you@example.com --role admin --name "Your Name"
```

The first start downloads the public dataset (92 MB), loads it and trains the models: about 10 minutes after the images are
built. Watch it with `docker compose logs -f setup`. Then open http://localhost:3001. For answers written by a language model,
put a free [Groq key](https://console.groq.com/keys) in `.env` as `GROQ_API_KEY` and run `docker compose up -d` again.

Problems? See [Troubleshooting](docs/deployment.md#troubleshooting).

## How well it works

Measured on this project's own data; details in the [evaluation report](reports/phase15/evaluation_report.md).

| Part | Result |
| --- | --- |
| Delay model | ROC AUC 0.770 to 0.790 in each of the 7 months after training. A one-line rule on the shipping mode reaches 0.771 to 0.787, so the model's value is the calibrated probability and the reasons, not the ranking. |
| Demand forecast | Good before October 2017. After that each product in the dataset sells for a week or two and stops, the forecast fails, and NEXUS says so on every page that uses it. |
| Supplier score | Did not rank suppliers by later lateness in 16 of 27 periods. Shown as a guide, not a prediction. |
| AI analyst | 12 of 20 new questions answered well in the last independent round. 8 of 8 attacks changed and revealed nothing. |
| Document search | 22 of 24 new questions correct, 6 of 6 unanswerable ones declined. |
| Speed | 95% of KPI requests within 1.4 s with 10 people at once, on a laptop. |

## The data is partly synthetic

- **Real:** 65,752 orders from 2015 to January 2018,
  [DataCo Smart Supply Chain](https://doi.org/10.17632/8gx2fvg2k6.5) (Constante, Silva, Pereira, 2019), CC BY 4.0. NEXUS renames
  and cleans it and drops personal fields.
- **Synthetic:** suppliers, purchase orders, stock, carriers, lanes and documents, generated from a fixed seed.

Every page names the origin of its figures. Results about suppliers and stock show that the method works, not how a real
company behaves. All known limits are in [data_limitations.md](docs/data_limitations.md).

## Documentation

| | |
| --- | --- |
| [Architecture](docs/architecture.md) | Diagrams: system, data, AI analyst, approval, deployment |
| [Deployment](docs/deployment.md) | One computer, a server with HTTPS, cloud, backup, updates, troubleshooting |
| [API](docs/api/README.md) | Login, conventions, examples, [all 71 endpoints](docs/api/endpoints.md) |
| [Demo](docs/demo_scenarios.md) | Six walkthroughs with the figures you will see |
| [Development](docs/development.md) | Run from source, repeat each phase, run the checks |
| [Decisions](docs/decisions) | Why each technology and method was chosen |
| [Requirements](docs/requirements_traceability.md) | Each requirement and the tests that check it |
| [Project summary](docs/project_summary.md) | One page, with lines for a resume |

## Layout

```
backend/    FastAPI app, analytics, agents, optimizer, alerts, jobs, migrations
frontend/   Next.js website
ml/         delay model, supplier score, demand forecast, monitoring
pipelines/  loading, cleaning and generating data
scripts/    command-line programs
configs/    every threshold, weight and schedule
docker/     Dockerfiles, backup script, HTTPS proxy
tests/      backend tests (website tests are in frontend/tests and frontend/e2e)
reports/    generated reports of each phase
docs/       guides, decisions, data documentation
```

Built with Python 3.14, FastAPI, PostgreSQL 16 with pgvector, Next.js 16, scikit-learn, LightGBM, OR-Tools, LangGraph and Docker Compose.
