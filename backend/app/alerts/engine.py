"""Alert engine: evaluate the rules at an as-of date, prioritise, and merge the result into app.alerts
without duplicates (FR-H-3).

- fingerprint = alert type | entity | firing condition. At most one unresolved alert per fingerprint
  (a partial unique index enforces it). Seeing the condition again updates that row: evidence,
  severity, priority, occurrences. Nothing new is inserted.
- an escalation of an acknowledged alert reopens it, so a person sees that it got worse.
- an unresolved alert whose condition was not met in `auto_resolve_after_missed_runs` consecutive
  later runs is resolved automatically, with the reason. Runs are counted per as-of date
  (app.alert_runs), so re-running the same date changes nothing.
- a run never moves an alert backwards: a run dated before an alert's last sighting leaves it alone.
- a rule that raises an error is recorded in the run and its alerts are left untouched.
"""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import yaml
from sqlalchemy import Engine, text

from backend.app.alerts.rules import RULES

ROOT = Path(__file__).resolve().parents[3]
RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "configs" / "alerts.yaml").read_text(encoding="utf-8"))


def _js(v) -> str:
    return json.dumps(v, default=str, sort_keys=True)


def thresholds(engine: Engine, cfg: dict) -> dict:
    """configs/alerts.yaml merged with the admin overrides in app.alert_settings (FR-H-4)."""
    out = {r: dict(p) for r, p in cfg["rules"].items()}
    with engine.connect() as c:
        for rule, key, value in c.execute(text("SELECT rule, key, value FROM app.alert_settings")).all():
            if rule in out and key in out[rule]:
                v = float(value)
                out[rule][key] = int(v) if isinstance(cfg["rules"][rule][key], int) and v.is_integer() else v
    return out


def fingerprint(c: dict) -> str:
    return f"{c['alert_type']}|{c['entity_type']}:{c['entity_id']}|{c['condition']}"


def priority(severity: str, exposure: float, cfg: dict) -> float:
    return round(10 * cfg["severity_rank"][severity] + min(9.99, math.log10(1 + max(0.0, exposure or 0.0))), 2)


def evaluate(engine: Engine, cfg: dict, as_of: date, rules: list[str] | None = None) -> dict:
    th = thresholds(engine, cfg)
    names = rules or list(RULES)
    cands, errors = [], {}
    for n in names:
        try:
            for c in RULES[n](engine, th[n], as_of):
                c["fingerprint"] = fingerprint(c)
                c["priority"] = priority(c["severity"], c["exposure_value"], cfg)
                c["evidence"]["exposure_value"] = round(float(c["exposure_value"]), 2)
                cands.append(c)
        except Exception as e:      # recorded, and this rule's alerts are left as they are
            errors[n] = f"{type(e).__name__}: {e}"
    seen = set()
    uniq = []
    for c in sorted(cands, key=lambda c: -c["priority"]):
        if c["fingerprint"] not in seen:
            seen.add(c["fingerprint"])
            uniq.append(c)
    return {"candidates": uniq, "errors": errors, "evaluated": [n for n in names if n not in errors],
            "thresholds": {n: th[n] for n in names}}


def _event(conn, alert_id: int, event: str, details: dict, user_id: int | None = None) -> None:
    conn.execute(text("""INSERT INTO app.alert_events (alert_id, event, user_id, details)
                         VALUES (:a, :e, :u, CAST(:d AS jsonb))"""), {"a": alert_id, "e": event, "u": user_id, "d": _js(details)})


def sync(engine: Engine, ev: dict, as_of: date, cfg: dict) -> dict:
    types = ev["evaluated"]
    n = {"created": 0, "updated": 0, "unchanged": 0, "escalated": 0, "deescalated": 0, "reopened": 0,
         "auto_resolved": 0, "missed": 0, "skipped_older_run": 0}
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('nexus_alert_engine'))"))
        conn.execute(text("""INSERT INTO app.alert_runs (as_of_date, rules, thresholds, counts, errors, method_version)
                             VALUES (:d, :r, CAST(:t AS jsonb), '{}'::jsonb, CAST(:e AS jsonb), :v)"""),
                     {"d": as_of, "r": types, "t": _js(ev["thresholds"]), "e": _js(ev["errors"]), "v": cfg["method_version"]})
        rows = conn.execute(text("""SELECT * FROM app.alerts WHERE status <> 'resolved' AND alert_type = ANY(:t)
                                    FOR UPDATE"""), {"t": types}).mappings().all()
        existing = {r["fingerprint"]: r for r in rows}
        for c in ev["candidates"]:
            old = existing.get(c["fingerprint"])
            if old is None:
                aid = conn.execute(text("""
                    INSERT INTO app.alerts (alert_type, severity, fingerprint, entity_type, entity_id, evidence,
                                            recommended_action, title, as_of_date, priority, rule_version)
                    VALUES (:t, :s, :f, :et, :ei, CAST(:ev AS jsonb), :ra, :ti, :d, :p, :v) RETURNING alert_id"""),
                    {"t": c["alert_type"], "s": c["severity"], "f": c["fingerprint"], "et": c["entity_type"],
                     "ei": c["entity_id"], "ev": _js(c["evidence"]), "ra": c["recommended_action"], "ti": c["title"],
                     "d": as_of, "p": c["priority"], "v": cfg["method_version"]}).scalar_one()
                _event(conn, aid, "created", {"as_of": as_of, "severity": c["severity"], "priority": c["priority"]})
                n["created"] += 1
                continue
            if old["as_of_date"] is not None and as_of < old["as_of_date"]:
                n["skipped_older_run"] += 1
                continue
            same = (old["as_of_date"] == as_of and old["severity"] == c["severity"]
                    and _js(old["evidence"]) == _js(json.loads(_js(c["evidence"]))))
            if same:
                n["unchanged"] += 1
                continue
            up = RANK[c["severity"]] - RANK[old["severity"]]
            reopen = up > 0 and old["status"] == "acknowledged"
            conn.execute(text("""
                UPDATE app.alerts SET severity = :s, evidence = CAST(:ev AS jsonb), recommended_action = :ra, title = :ti,
                       priority = :p, as_of_date = :d, updated_at = now(), last_seen_at = now(), missed_runs = 0,
                       occurrences = occurrences + CASE WHEN as_of_date IS DISTINCT FROM :d THEN 1 ELSE 0 END,
                       status = CASE WHEN :ro THEN 'open' ELSE status END,
                       acknowledged_by = CASE WHEN :ro THEN NULL ELSE acknowledged_by END,
                       acknowledged_at = CASE WHEN :ro THEN NULL ELSE acknowledged_at END
                WHERE alert_id = :a"""),
                {"s": c["severity"], "ev": _js(c["evidence"]), "ra": c["recommended_action"], "ti": c["title"],
                 "p": c["priority"], "d": as_of, "ro": reopen, "a": old["alert_id"]})
            kind = "escalated" if up > 0 else "deescalated" if up < 0 else "updated"
            _event(conn, old["alert_id"], kind, {"as_of": as_of, "from": old["severity"], "to": c["severity"],
                                                 "priority": c["priority"]})
            n[kind] += 1
            if reopen:
                _event(conn, old["alert_id"], "reopened", {"reason": f"escalated from {old['severity']} to {c['severity']}",
                                                           "was_acknowledged_by": old["acknowledged_by"]})
                n["reopened"] += 1
        found = {c["fingerprint"] for c in ev["candidates"]}
        need = int(cfg["auto_resolve_after_missed_runs"])
        for fp, old in existing.items():
            if fp in found or (old["as_of_date"] is not None and as_of <= old["as_of_date"]):
                continue
            missed = conn.execute(text("""SELECT count(DISTINCT as_of_date) FROM app.alert_runs
                                          WHERE as_of_date > :last AND as_of_date <= :d AND :t = ANY(rules)"""),
                                  {"last": old["as_of_date"], "d": as_of, "t": old["alert_type"]}).scalar_one()
            if missed >= need:
                note = f"condition not met in {missed} runs since {old['as_of_date']} (last run {as_of})"
                conn.execute(text("""UPDATE app.alerts SET status = 'resolved', resolved_at = now(), updated_at = now(),
                                            missed_runs = :m, resolution_note = :note WHERE alert_id = :a"""),
                             {"m": missed, "note": note, "a": old["alert_id"]})
                _event(conn, old["alert_id"], "auto_resolved", {"as_of": as_of, "missed_runs": missed})
                n["auto_resolved"] += 1
            else:
                conn.execute(text("UPDATE app.alerts SET missed_runs = :m WHERE alert_id = :a"),
                             {"m": missed, "a": old["alert_id"]})
                n["missed"] += 1
        conn.execute(text("""UPDATE app.alert_runs SET counts = CAST(:c AS jsonb)
                             WHERE run_id = (SELECT max(run_id) FROM app.alert_runs)"""), {"c": _js(n)})
    return n


def run(engine: Engine, cfg: dict | None = None, as_of: date | str | None = None, rules: list[str] | None = None) -> dict:
    cfg = cfg or load_config()
    d = date.fromisoformat(str(as_of or cfg["as_of"]))
    ev = evaluate(engine, cfg, d, rules)
    counts = sync(engine, ev, d, cfg)
    by: dict = {}
    for c in ev["candidates"]:
        by.setdefault(c["alert_type"], {}).setdefault(c["severity"], 0)
        by[c["alert_type"]][c["severity"]] += 1
    return {"as_of": str(d), "fired": len(ev["candidates"]), "by_type": by, "counts": counts, "errors": ev["errors"]}
