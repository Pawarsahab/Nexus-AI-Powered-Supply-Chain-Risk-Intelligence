# ADR 0013: testing, evaluation and monitoring (Phase 15)

Status: accepted, 2026-12-11. Requirements: NFR-ML-3, NFR-OBS-1 to -3, NFR-MAINT-1 to -3, NFR-SEC-1 to -8,
NFR-PERF-1 to -4, NFR-COST-1, FR-P-5, FR-B-10.

## Context

Every phase so far tested its own parts. This phase checks the whole: do the models still hold on later data, does
the analyst answer questions it was not built around, what happens when something breaks, and is each Phase 1
requirement tested.

## Decisions

1. **A model is judged by what happened after it was trained.** `scripts/monitor_models.py` replays each month. Drifted
   inputs alone never lead to "retrain": the advice also needs lost accuracy, and a challenger trained the same way
   must win by a set margin. When no candidate beats having no forecast, the advice is `stop_using`. The limits are in
   `configs/monitoring.yaml`. The result is advice: a person decides, and nothing is retrained or switched off by itself.
2. **A warning travels with the number.** When the forecast is judged unusable, the forecasting, inventory and
   optimisation pages and the analyst's results say so.
3. **The analyst reads through its own database role.** Its tools use `nexus_readonly` in read-only transactions, so an
   injected instruction cannot write even if a tool had a fault.
4. **Every question has a budget** of tokens and seconds. After that the answer comes from the tables. Tokens and list
   price are stored per question; traces are labelled user, evaluation or test so they are never mixed.
5. **Evaluation questions come from someone else.** Another model wrote questions in the voice of each role without seeing
   the tools, all were kept, and expected values come from SQL, not from the tools. A second set was asked once
   after the faults were fixed. The answers are graded by reading, because a value can appear in a wrong sentence.
6. **Failures are tested by causing them**: database down, slow query, missing model file, dropped or garbled replies
   from Groq, used-up quota, a solver without time.
7. **One command runs every check**: `scripts/check.py` (lint, types, traceability, tests with coverage, website, known
   vulnerabilities). `docs/requirements_traceability.yaml` links each requirement to its tests, and a test fails when one
   is missing.
8. **Type checks run without pandas stubs.** The stubs reported over 4,000 errors about themselves and hid the real ones.

## Alternatives considered

- **Evidently or a hosted monitoring service.** More charts, but another dependency and, for a hosted one, data leaving
  the computer. The three checks needed are a few hundred lines over tables that already exist.
- **LangSmith for agent traces.** Phase 1 allowed it or a local table; the local table costs nothing and keeps questions here.
- **A language model as the judge of answers.** Cheaper to repeat, but its errors are the kind being looked for.
- **Retraining on a schedule.** Monthly retraining changed the delay model's ROC AUC by -0.0005 on average, so it would add
  risk and no accuracy.

## Consequences

- The demand forecast stays visible with a warning. Making it useful again needs data in which products keep selling.
- The grades are one reader's judgement and are stored with reasons so they can be challenged.
- Checks run on this computer. Running them on GitHub (the second half of NFR-MAINT-1) waits for Phase 16.
- The API still connects as the database owner. A separate login with fewer rights needs a password that the owner of
  the installation sets, so it belongs to the deployment guide in Phase 16.
