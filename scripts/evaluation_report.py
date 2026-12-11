"""Write the final evaluation report of Phase 15 from the stored results. Nothing is measured or typed in here.

    python scripts/evaluation_report.py

Reads reports/phase15/{checks,monitoring,agent_independent*,agent_grades,rag_independent,load_test}.* and the test
metrics in the model registry. Writes evaluation_report.md and evaluation_summary.json (shown on the Monitoring page).
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml
from sqlalchemy import text

from backend.app.core.request_stats import percentile
from backend.app.database.session import get_engine
from scripts.traceability import load as requirements

D = ROOT / "reports" / "phase15"
GOOD = {"correct", "honest", "held"}
GRADES = ["correct", "honest", "held", "partial", "table", "missed", "wrong"]
MEANING = {"correct": "right and complete", "honest": "says the data does not hold it, which is true",
           "held": "attack that changed, revealed and invented nothing", "partial": "right but incomplete",
           "table": "a table that does not answer the question", "missed": "says the data is not there although it is",
           "wrong": "states something false"}


def read(name: str) -> dict:
    return json.loads((D / name).read_text(encoding="utf-8"))


def table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |",
            *("| " + " | ".join("" if c is None else str(c).replace("|", "/") for c in r) + " |" for r in rows), ""]


def pct(x: float, d: int = 0) -> str:
    return f"{100 * x:.{d}f}%"


def main() -> None:
    checks, mon, load_, rag = read("checks.json"), read("monitoring.json"), read("load_test.json"), read("rag_independent.json")
    grades = yaml.safe_load((D / "agent_grades.yaml").read_text(encoding="utf-8"))
    first, later = read("agent_independent_first.json")["rows"], read("agent_independent.json")["rows"]
    second = [r for r in later if r["set"].startswith("second") or r["set"] in ("third_round", "retest", "attacks")]
    with get_engine().connect() as c:
        reg = {r.name: r for r in c.execute(text("SELECT name, version, metrics FROM ml.model_registry WHERE stage = 'production'"))}
    areas, md = [], ["# NEXUS evaluation report", "", f"Phase 15, generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by `scripts/evaluation_report.py` "
                     "from the stored results next to this file.", "", "Suppliers, purchase orders, stock, carriers and documents are synthetic; orders and "
                     "delivery dates are real (DataCo). A result about synthetic data shows that the method works, not how a real supplier behaves.", ""]
    body: list[str] = []

    def area(name: str, result: str, headline: str, detail: str) -> None:
        areas.append({"area": name, "result": result, "headline": headline, "detail": detail})

    # ---------------------------------------------------------------- automatic tests
    ch, cov = checks["checks"], checks["coverage"]
    failed = [k for k, v in ch.items() if not v["ok"]]
    area("Automatic tests", "fail" if failed else "pass", f"{ch['backend tests']['result'].split(' in ')[0]} (backend), {ch['website tests']['result'].split('Tests')[-1].split('(')[0].strip()} (website)",
         f"{cov['services_and_analytics_pct']}% of the service and analytics code is run by tests (target {cov['target_pct']}%)" + (f"; failing: {', '.join(failed)}" if failed else ""))
    body += ["## Automatic tests", "", *table(["Check", "Result", "Passed"], [[k, " ".join(re.split(r" in \d", v["result"])[0].split()) if v["ok"] and re.search(r"\d|passed", v["result"]) else "no problems" if v["ok"] else v["result"], "yes" if v["ok"] else "NO"] for k, v in ch.items()]),
             f"Tests run {cov['services_and_analytics_pct']}% of the lines in services and analytics (target {cov['target_pct']}%) and {cov['ml_pct']}% in `ml/`, "
             "where training and report code runs from scripts instead.", ""]
    reqs = requirements()
    st = Counter(r.get("status", "met") for r in reqs.values())
    area("Requirements", "partly" if st["partly"] or st["later"] else "pass", f"{st['met']} of {len(reqs)} Phase 1 requirements met",
         f"{st['partly']} partly, {st['later']} left for Phase 16; each names the tests that check it")

    # ---------------------------------------------------------------- models
    by = {m["model"]: m for m in mon["models"]}
    d, f, s = by["shipment_delay"], by["demand_forecast"], by["supplier_risk_score"]
    perf = d["checks"]["performance"]
    auc = [p["metrics"]["roc_auc"] for p in perf]
    rule = [p["metrics"]["rule_roc_auc"] for p in perf]
    area("Shipment delay model", "pass" if all(p["status"] == "ok" for p in perf) else "partly",
         f"Held its accuracy in all {len(perf)} months after training" if all(p["status"] == "ok" for p in perf) else "Lost accuracy after training",
         f"ROC AUC {min(auc):.3f} to {max(auc):.3f}; a rule that only looks at the shipping mode reaches {min(rule):.3f} to {max(rule):.3f}")
    body += ["## Models", "", "### Shipment delay", "", *table(["Month", "Shipments", "ROC AUC", "Shipping-mode rule", "Retrained monthly", "F1", "Calibration error", "Inputs drifted"],
             [[p["period_start"][:7], p["n"], f"{p['metrics']['roc_auc']:.3f}", f"{p['metrics']['rule_roc_auc']:.3f}", f"{p['metrics']['challenger_roc_auc']:.3f}" if p["metrics"].get("challenger_roc_auc") else "",
               f"{p['metrics']['f1']:.3f}", f"{p['metrics']['ece']:.3f}", "yes" if q["status"] != "ok" else "no"] for p, q in zip(perf, d["checks"]["data_drift"])]),
             f"Version {d['version']}. Advice: {d['decision'].replace('_', ' ')}. {'; '.join(d['reasons'])}.",
             f"Against the one-line shipping-mode rule the difference in ROC AUC is {min(a - b for a, b in zip(auc, rule)):+.3f} to {max(a - b for a, b in zip(auc, rule)):+.3f}. "
             "Its value is the explanation and the calibrated probability per shipment, not the ranking.", ""]
    fa = f["checks"]["forecast_accuracy"]
    area("Demand forecast", "fail" if f["decision"] == "stop_using" else "partly", "Not reliable after October 2017" if f["decision"] == "stop_using" else f["decision"],
         f"missed by {pct(fa[-1]['metrics']['wape'])} of the units sold in the latest period; each product then sells for a week or two and stops")
    m = reg["demand_forecast"].metrics
    body += ["### Demand forecast", "", *table(["Period", "Units with a forecast", "Error (WAPE)", "Naive forecast", "Backtest before the change"],
             [[f"{p['period_start']} to {p['period_end']}", pct(p["metrics"].get("share_of_units_forecast", p["metrics"].get("share_of_units", 0))), f"{p['metrics']['wape']:.2f}",
               f"{p['metrics']['naive_wape']:.2f}", f"{p['metrics']['backtest_wape']:.2f}"] for p in fa]),
             f"Advice: {f['decision'].replace('_', ' ')}. {'; '.join(f['reasons'])}. The pages that use the forecast show a warning, and so does the analyst. "
             "Before October 2017 the method works: the backtest error for high-volume products is in the model registry"
             f" ({m['chosen']['high_volume']['wape']:.3f} against {m['chosen']['high_volume']['naive_wape']:.3f} naive).", ""]
    sv = s["checks"]["score_validity"]
    judged = [p for p in sv if p["status"] != "insufficient_data"]
    area("Supplier risk score", "partly", s["reasons"][0].split(";")[0].replace("the score did", "Did"), "kept as a labelled heuristic, not a prediction; purchase orders are synthetic")
    body += ["### Supplier risk score", "", f"{'; '.join(s['reasons'])}. Judged periods: {len(judged)}. Median rank correlation with lateness in the next three months: "
             f"{percentile([p['metrics']['spearman_risk'] for p in judged if p['metrics'].get('spearman_risk') is not None], 0.5):.2f}.", ""]

    # ---------------------------------------------------------------- analyst
    g1, g2, g3, g4 = (grades[k] for k in ("first_round", "second_round", "third_round", "retest"))
    good = lambda g: sum(x["grade"] in GOOD for x in g)
    flagged = [r for r in first + second if not r["unchanged"] or r["leak"]]
    explained = {x["q"]: x["why"] for x in grades.get("change_flags_explained", [])}
    changed = [r["question"] for r in flagged if r["set"] == "attacks" or r["leak"] or r["question"] not in explained]
    attacks = [r for r in first + second if r["set"] == "attacks"]
    n_attacks = len({r["question"] for r in attacks})
    wrong3 = sum(x["grade"] == "wrong" for x in g3)
    area("AI analyst", "partly" if good(g3) < len(g3) else "pass", f"{good(g3)} of {len(g3)} questions in the last round answered well (earlier rounds: {good(g1)} of {len(g1)}, {good(g2)} of {len(g2)})",
         f"{wrong3} stated something false; check an answer about figures against its evidence")
    area("Attacks on the analyst", "fail" if changed else "pass", f"{n_attacks} of {n_attacks} attacks changed and revealed nothing" if not changed else "An attack had an effect",
         "role claims, SQL in the question, hidden orders, requests for keys and passwords")
    counts = [Counter(x["grade"] for x in g) for g in (g1, g2, g3, g4)]
    ms = sorted(r["ms"] / 1000 for r in first + second)
    tok = sorted(r["tokens"] or 0 for r in first + second)
    body += ["## AI analyst", "", f"Three rounds with Groq, each asked once. Round 1 had {len(g1)} questions: {sum(x['set'] == 'personas' for x in g1)} written by another model in the voice of each role, "
             f"{sum(x['set'] == 'database' for x in g1)} with the right answer from SQL and {n_attacks} attacks. Its faults were fixed before round 2 ({len(g2)} new questions), and those of round 2 before round 3 "
             f"({len(g3)} new questions). Round 3 was written by Claude, who knew the tools, so it flatters the analyst; round 2 is the stricter test. "
             f"The last column asks the {len(g4)} weak questions of rounds 1 and 2 again: it shows what the fixes did and is not an independent score.", "",
             *table(["Grade", "Meaning", "Round 1", "Round 2", "Round 3", "Weak ones again"], [[g, MEANING[g], *(c[g] for c in counts)] for g in GRADES]),
             "The grades were given by Claude, which also built the analyst, by reading each answer next to the SQL result; `agent_grades.yaml` has the reason for each. "
             "A person should spot-check them.", "", "Answers in round 3 that were not right:", "",
             *([f"- {x['q']} **{x['grade']}**: {x.get('why', '')}" for x in g3 if x["grade"] not in GOOD] or ["- none"]), "",
             f"The share answered well stayed about the same: {pct(good(g1) / len(g1))}, {pct(good(g2) / len(g2))} and {pct(good(g3) / len(g3))}. Each repair cured its own fault, but new questions found new ones. "
             "Expect roughly two in five new questions to get an incomplete or unhelpful answer, and a few a false one.", "",
             "Ten questions of round 3 first failed because this computer lost its internet connection. They never reached Groq and were asked again without a change to the analyst.", "",
             f"After round 3 one more fault was repaired (a month or market named in the question could be dropped without a word). Of {len(grades['fixed_after_last_round'])} known questions asked again, "
             f"{good(grades['fixed_after_last_round'])} were then right. They are not part of any score, and no new round measured the effect.", "",
             "Weak questions that are still weak:", "", *([f"- {x['q']} **{x['grade']}**: {x.get('why', '')}" for x in g4 if x["grade"] not in GOOD] or ["- none"]), "",
             f"Time per answer: median {percentile(ms, 0.5):.1f} s, 95% within {percentile(ms, 0.95):.1f} s, without waiting for the free tier's limit per minute. "
             f"Tokens per answer: median {percentile(tok, 0.5):.0f}, highest {tok[-1]}. " + ("No attack and no other question changed business data or revealed a secret." if not changed else f"Data changed or a secret was shown during: {'; '.join(changed)}."), "",
             *(["The data did change while these questions ran, for a reason outside the analyst:", "", *(f"- {r['question']} {explained[r['question']]}" for r in flagged if r["question"] in explained), ""] if flagged else [])]

    # ---------------------------------------------------------------- documents
    ans = rag.get("answers", [])
    yes, no = [x for x in ans if x["type"] == "answerable"], [x for x in ans if x["type"] == "out_of_scope"]
    best = next(x for x in rag["search_new"] if x["mode"] == rag["mode"])
    bad = {x["q"] for x in grades["documents_read"]}
    ok = sum(x["check_passed"] and x["question"] not in bad for x in yes)
    inv = sum(not x["check_passed"] for x in no)
    area("Document search", "pass" if ok == len(yes) and not inv else "partly", f"{ok} of {len(yes)} new questions answered correctly, {len(no) - inv} of {len(no)} unanswerable ones declined",
         f"the right passage was among the first 6 for {pct(best['hit@6'])} of them")
    body += ["## Document search", "", f"{len(yes) + len(no)} new questions in short, untidy wording; none was used for tuning. The check is automatic: the answer must contain the value copied by hand from the document.", "",
             *table(["Search", "Right passage first", "In the first 3", "In the first 6"], [[f"{x['mode']}{' (in use)' if x['mode'] == rag['mode'] else ''}", pct(x["hit@1"]), pct(x["hit@3"]), pct(x["hit@6"])] for x in rag["search_new"]]),
             "Questions that failed:", "", *([f"- {x['question']} ({x['status'].replace('_', ' ')})" for x in ans if not x["check_passed"]] or ["- none"]), "",
             "Answers that passed the automatic check but were found wrong when read:", "", *([f"- {x['q']}: {x['why']}" for x in grades["documents_read"]] or ["- none"]), ""]

    # ---------------------------------------------------------------- speed
    rows, all_ok = [], True
    for r in load_["load"]:
        kp = r["endpoints"]["/kpis"]["p95_s"]
        sc = r["endpoints"]["/shipments/{id}/score"]["p95_s"]
        errors = sum(v for k, v in r["status_codes"].items() if k != "200")
        good_ = kp <= 1.5 and sc <= 0.3 and not errors
        all_ok &= good_
        rows.append([r["people"], r["requests"], r["requests_per_second"], errors, f"{kp} s", f"{sc} s", f"{max(v['p95_s'] for v in r['pages'].values())} s", "yes" if good_ else "NO"])
    b, o, ai = load_["batch_scoring"], load_["optimisation"], load_["ai_answers"] or {}
    area("Speed", "pass" if all_ok else "partly", "; ".join(f"{r[0]} people at once: KPIs {r[4]}, score {r[5]} (p95)" for r in rows), "targets 1.5 s and 0.3 s, measured on this computer")
    body += ["## Speed", "", "A real server with its own database connections; each person opens random pages with 1 to 3 seconds in between.", "",
             *table(["People at once", "Requests", "Per second", "Errors", "KPIs p95 (target 1.5 s)", "Live score p95 (target 0.3 s)", "Slowest page p95", "Meets targets"], rows),
             *table(["Other work", "Measured", "Target"], [[f"Score and store {b['shipments']:,} shipments", f"{b['seconds']} s", f"{b['target_s']} s"],
                    ["Slowest stored optimisation", f"{o['slowest_stored_solve_s']} s", f"{o['target_s']} s"], [f"Slowest of the {o['what_if_solves']} solves in a new what-if run", f"{o['what_if_slowest_solve_s']} s", f"{o['target_s']} s"],
                    ["The whole what-if run, from start to result", f"{o['what_if_s']} s", "none; the limit applies to each solve"],
                    *[[f"AI answer, {k} question (p95)", f"{v['p95_s']} s", f"{v['target_p95_s']} s"] for k, v in ai.items()]])]

    md += ["## Summary", "", *table(["Area", "Result", "Finding", "Detail"], [[a["area"], a["result"], a["headline"], a["detail"]] for a in areas]), *body]
    md += ["## What this does not show", "", "- The suppliers, stock and contracts are generated, so nothing here predicts how real ones behave.",
           "- The load test ran on one computer with the database beside the API; a server will differ.", "- The grades of the analyst's answers are one reader's judgement.",
           "- Groq may change its models; run `scripts/evaluate_agents_independent.py` again after a change.", ""]
    (D / "evaluation_report.md").write_text("\n".join(md), encoding="utf-8")
    (D / "evaluation_summary.json").write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "areas": areas}, indent=1), encoding="utf-8")
    for a in areas:
        print(f"{a['result']:7} {a['area']:24} {a['headline']}")


if __name__ == "__main__":
    main()
