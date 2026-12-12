# Project summary

**NEXUS** is a supply chain risk intelligence platform built end to end: data pipeline, database, machine learning, optimization, an
AI analyst, an API, a website, and deployment. It answers four questions: what will be late, who is getting worse, what will run
out, and what should we do about it.

## The short version

- **Data:** 65,752 real orders (180,519 order lines) from the public DataCo dataset, with a labelled synthetic supply side, loaded
  through 42 quality checks.
- **Models:** delay prediction with reasons (logistic regression, SHAP), supplier risk score, demand forecast, each compared with a simple
  baseline and monitored month by month.
- **Decisions:** purchase, transfer and routing plans from a solver (OR-Tools), checked by independent code, approved by a person.
- **AI analyst:** LangGraph agents with 17 fixed read-only tools. Every figure is compared with its source before it is shown.
- **Product:** 71 API endpoints, 14 pages, 7 roles, audit log.
- **Operation:** one command starts six containers from an empty disk, trains the models and serves the site.

## For a resume

Use the lines that fit the job. Each number is measured in this repository; say "personal project" and that part of the data is
synthetic.

> **NEXUS, supply chain risk intelligence platform** (personal project) | Python, FastAPI, PostgreSQL, Next.js, scikit-learn,
> OR-Tools, LangGraph, Docker
>
> - Built a full-stack platform (71 API endpoints, 14 pages, role-based access, audit log) on 65,752 real orders, with a synthetic
>   supply side kept separate and labelled.
> - Trained a shipment delay model with explanations (ROC AUC 0.77 to 0.79 over 7 later months), compared it with a one-line rule,
>   and reported openly that the ranking gain was small.
> - Wrote purchase, transfer and routing optimizers in OR-Tools; in a simulated loss of the largest supplier, replanning won back 35%
>   of the extra procurement cost.
> - Built a multi-agent AI analyst that cannot write SQL and whose figures are checked against their source; 8 of 8 attack prompts
>   changed and revealed nothing.
> - Set up monitoring that found the demand forecast had stopped working and shows that warning on every page that uses it.
> - Packaged everything in Docker Compose with migrations, a least-privilege database login, backups and HTTPS, covered by more than
>   300 automated tests.

**One sentence:** "I built a platform that predicts supply chain problems, proposes a plan and explains it with evidence, and I
measured where it works and where it does not."

## Questions you may get

| Question | Answer |
| --- | --- |
| Why is the delay model hardly better than a rule? | In this dataset delivery time depends almost only on the shipping mode. I kept the model for its probabilities and reasons, and reported the comparison. |
| Why synthetic suppliers? | No public dataset has orders, suppliers and stock together. The generator has a fixed seed, its hidden truth is locked away from the models, and every row is labelled. |
| How do you stop the AI from inventing numbers? | It can only call fixed tools. Code compares every figure in the answer with the tool results; a mismatch means one rewrite, then plain tables. |
| How good is the AI analyst? | 12 of 20 new questions answered well in the last independent round. Good for exploring, not for unchecked decisions. |
| What would you do next? | Connect a live order feed, then test the supplier score on real purchase orders. |
| Why no microservices or message queue? | One team, one database, a few jobs a day. The packages are separate, so a part can be split off when it needs to be. |
