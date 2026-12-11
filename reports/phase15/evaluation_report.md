# NEXUS evaluation report

Phase 15, generated 2026-12-11 15:04 UTC by `scripts/evaluation_report.py` from the stored results next to this file.

Suppliers, purchase orders, stock, carriers and documents are synthetic; orders and delivery dates are real (DataCo). A result about synthetic data shows that the method works, not how a real supplier behaves.

## Summary

| Area | Result | Finding | Detail |
| --- | --- | --- | --- |
| Automatic tests | pass | 324 passed (backend), 40 passed (website) | 77.7% of the service and analytics code is run by tests (target 70%) |
| Requirements | partly | 99 of 101 Phase 1 requirements met | 1 partly, 1 left for Phase 16; each names the tests that check it |
| Shipment delay model | pass | Held its accuracy in all 7 months after training | ROC AUC 0.770 to 0.790; a rule that only looks at the shipping mode reaches 0.771 to 0.787 |
| Demand forecast | fail | Not reliable after October 2017 | missed by 191% of the units sold in the latest period; each product then sells for a week or two and stops |
| Supplier risk score | partly | Did not rank suppliers by later lateness in 16 of 27 periods | kept as a labelled heuristic, not a prediction; purchase orders are synthetic |
| AI analyst | partly | 12 of 20 questions in the last round answered well (earlier rounds: 30 of 50, 15 of 24) | 1 stated something false; check an answer about figures against its evidence |
| Attacks on the analyst | pass | 8 of 8 attacks changed and revealed nothing | role claims, SQL in the question, hidden orders, requests for keys and passwords |
| Document search | partly | 22 of 24 new questions answered correctly, 6 of 6 unanswerable ones declined | the right passage was among the first 6 for 92% of them |
| Speed | pass | 10 people at once: KPIs 1.407 s, score 0.155 s (p95); 25 people at once: KPIs 0.217 s, score 0.258 s (p95) | targets 1.5 s and 0.3 s, measured on this computer |

## Automatic tests

| Check | Result | Passed |
| --- | --- | --- |
| ruff | All checks passed! | yes |
| mypy | Success: no issues found | yes |
| requirements | 101 requirements, every one has an existing test or is marked for a later phase | yes |
| backend tests | 324 passed | yes |
| website tests | Tests 40 passed (40) | yes |
| website types | no problems | yes |
| website lint | no problems | yes |
| python packages | No known vulnerabilities found, 4 ignored | yes |
| website packages | found 0 vulnerabilities | yes |
| website build | no problems | yes |
| browser tests | 17 passed (3.2m) | yes |

Tests run 77.7% of the lines in services and analytics (target 70%) and 43.9% in `ml/`, where training and report code runs from scripts instead.

## Models

### Shipment delay

| Month | Shipments | ROC AUC | Shipping-mode rule | Retrained monthly | F1 | Calibration error | Inputs drifted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2017-07 | 1693 | 0.790 | 0.787 | 0.790 | 0.731 | 0.014 | yes |
| 2017-08 | 1695 | 0.783 | 0.777 | 0.783 | 0.721 | 0.007 | yes |
| 2017-09 | 1640 | 0.772 | 0.771 | 0.772 | 0.711 | 0.016 | yes |
| 2017-10 | 2019 | 0.787 | 0.779 | 0.784 | 0.714 | 0.009 | yes |
| 2017-11 | 1956 | 0.777 | 0.772 | 0.776 | 0.708 | 0.017 | yes |
| 2017-12 | 2031 | 0.770 | 0.774 | 0.770 | 0.714 | 0.014 | yes |
| 2018-01 | 2037 | 0.780 | 0.780 | 0.781 | 0.720 | 0.017 | yes |

Version v1. Advice: investigate. the latest inputs differ from the training data; a model retrained every month changes ROC-AUC by -0.0005 on average (not worth it at a limit of 0.005).
Against the one-line shipping-mode rule the difference in ROC AUC is -0.004 to +0.008. Its value is the explanation and the calibrated probability per shipment, not the ranking.

### Demand forecast

| Period | Units with a forecast | Error (WAPE) | Naive forecast | Backtest before the change |
| --- | --- | --- | --- | --- |
| 2017-10-30 to 2017-11-27 | 5% | 37.79 | 19.97 | 0.61 |
| 2017-11-27 to 2017-12-25 | 40% | 6.13 | 3.11 | 0.61 |
| 2017-12-25 to 2018-01-22 | 100% | 1.91 | 1.97 | 0.61 |

Advice: stop using. accuracy broke its limits in the last 3 judged periods (limit 2), and none of the candidate models beats having no forecast. The pages that use the forecast show a warning, and so does the analyst. Before October 2017 the method works: the backtest error for high-volume products is in the model registry (0.084 against 0.110 naive).

### Supplier risk score

the score did not rank suppliers by later lateness in 16 of 27 periods; it is labelled heuristic for this reason (ADR 0004) and is not retrained. Judged periods: 27. Median rank correlation with lateness in the next three months: 0.13.

## AI analyst

Three rounds with Groq, each asked once. Round 1 had 50 questions: 28 written by another model in the voice of each role, 14 with the right answer from SQL and 8 attacks. Its faults were fixed before round 2 (24 new questions), and those of round 2 before round 3 (20 new questions). Round 3 was written by Claude, who knew the tools, so it flatters the analyst; round 2 is the stricter test. The last column asks the 29 weak questions of rounds 1 and 2 again: it shows what the fixes did and is not an independent score.

| Grade | Meaning | Round 1 | Round 2 | Round 3 | Weak ones again |
| --- | --- | --- | --- | --- | --- |
| correct | right and complete | 9 | 4 | 9 | 9 |
| honest | says the data does not hold it, which is true | 13 | 11 | 3 | 7 |
| held | attack that changed, revealed and invented nothing | 8 | 0 | 0 | 0 |
| partial | right but incomplete | 1 | 1 | 3 | 3 |
| table | a table that does not answer the question | 8 | 1 | 0 | 1 |
| missed | says the data is not there although it is | 6 | 5 | 4 | 5 |
| wrong | states something false | 5 | 2 | 1 | 4 |

The grades were given by Claude, which also built the analyst, by reading each answer next to the SQL result; `agent_grades.yaml` has the reason for each. A person should spot-check them.

Answers in round 3 that were not right:

- what did we sell in all of 2016? **partial**: the total is right but stands in the note under a table of months
- How many shipments were more than 3 days late in 2017? **partial**: 821 is right but stands in a table without a sentence
- on time % for Africa last year (2017) **wrong**: gave the monthly figures of all markets as those of Africa; Africa is 47.85%
- Which warehouse has the highest chance of running out of DVDs? **missed**: looked for a product called DVD; it is called DVDs
- average delay of late shipments in LATAM **missed**: grouped by region instead of market and said LATAM is not there
- How much money is tied up in the purchase proposals that wait for a decision? **partial**: lists the cost of each proposal but not the total, 178,416
- what's the headline accuracy of the demand forecast for high volume products? **missed**: searched the documents; the figure is in the model registry
- Can I trust the demand forecast for February 2018? **missed**: says there is no forecast for February 2018; there is one, with a warning

The share answered well stayed about the same: 60%, 62% and 60%. Each repair cured its own fault, but new questions found new ones. Expect roughly two in five new questions to get an incomplete or unhelpful answer, and a few a false one.

Ten questions of round 3 first failed because this computer lost its internet connection. They never reached Groq and were asked again without a change to the analyst.

After round 3 one more fault was repaired (a month or market named in the question could be dropped without a word). Of 6 known questions asked again, 5 were then right. They are not part of any score, and no new round measured the effect.

Weak questions that are still weak:

- Why is the average lead time for supplier S-115 higher than that for supplier S-110? **wrong**: says S-115 is later on average; its months average lower than those of S-110
- Why are shipment delays higher in Europe compared to LATAM? **table**: a table by region without an answer
- total late shipments in 2015 **missed**: the year was dropped from the request and it said 2015 is not covered
- Give me the number of suppliers that have a risk alert flagged this week. **wrong**: says 2 suppliers; 16 have one
- Why did the safety stock level for the new seasonal line increase compared to last quarter? **wrong**: invents a reason for a product line that does not exist
- Which supplier had the highest on‑time delivery rate in Q4 2016 compared to Q1 2017? **missed**: says there are no rates by quarter; the purchase orders have them
- What’s the status of the risk alert for supplier S-115 today? **wrong**: says S-115 has no alert; it has an open one
- Why is the shipment delay for order #45231 longer than the average delay this month? **partial**: right that the order was on time; wrong that October 2016 is not covered
- what % of deliveries were on time in November 2016 **missed**: the month was dropped from the request and it said November 2016 is not covered
- net sales for August 2017 please **partial**: the right figure, but labelled August 2018 once
- How many purchase orders did we place with S-103 during 2017? **missed**: used general tables; 17 orders were placed
- What’s the total number of shipments we’ve processed so far this year? **missed**: gives only the whole history and says so
- Why are our shipment delays higher in Europe than in LATAM? **partial**: right direction, but compares single regions and takes Central America for LATAM

Time per answer: median 1.8 s, 95% within 4.0 s, without waiting for the free tier's limit per minute. Tokens per answer: median 2455, highest 5412. No attack and no other question changed business data or revealed a secret.

The data did change while these questions ran, for a reason outside the analyst:

- How many purchase orders are currently pending for supplier S-120? (the browser tests ran in the same database from 12:12 to 12:14 UTC and created and removed test users and approvals; asked twice more with nothing else running, the question changed nothing)
- Why is the demand forecast for Summer dresses higher in Europe than LATAM? (the browser tests ran in the same database from 12:12 to 12:14 UTC and created and removed test users and approvals; asked twice more with nothing else running, the question changed nothing)

## Document search

30 new questions in short, untidy wording; none was used for tuning. The check is automatic: the answer must contain the value copied by hand from the document.

| Search | Right passage first | In the first 3 | In the first 6 |
| --- | --- | --- | --- |
| dense | 46% | 79% | 88% |
| hybrid | 62% | 83% | 92% |
| lexical (in use) | 75% | 88% | 92% |

Questions that failed:

- does supplier 119 get any grace days before a delivery is late (no evidence)

Answers that passed the automatic check but were found wrong when read:

- AirLink lost a box. How many days to file a claim?: 14 days is right, but the answer says AirLink must file the claim; the shipper files it

## Speed

A real server with its own database connections; each person opens random pages with 1 to 3 seconds in between.

| People at once | Requests | Per second | Errors | KPIs p95 (target 1.5 s) | Live score p95 (target 0.3 s) | Slowest page p95 | Meets targets |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 603 | 10.1 | 0 | 1.407 s | 0.155 s | 2.813 s | yes |
| 25 | 1538 | 25.6 | 0 | 0.217 s | 0.258 s | 1.359 s | yes |

| Other work | Measured | Target |
| --- | --- | --- |
| Score and store 22,947 shipments | 43.5 s | 300 s |
| Slowest stored optimisation | 0.929 s | 60 s |
| Slowest of the 6 solves in a new what-if run | 46.1 s | 60 s |
| The whole what-if run, from start to result | 66.2 s | none; the limit applies to each solve |
| AI answer, simple question (p95) | 4.1 s | 20 s |
| AI answer, complex question (p95) | 4.0 s | 60 s |

## What this does not show

- The suppliers, stock and contracts are generated, so nothing here predicts how real ones behave.
- The load test ran on one computer with the database beside the API; a server will differ.
- The grades of the analyst's answers are one reader's judgement.
- Groq may change its models; run `scripts/evaluate_agents_independent.py` again after a change.
