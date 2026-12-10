"""Measure API latency against the Phase 1 targets (NFR-PERF-1, -2, -4) and write
reports/phase13/api_benchmark.{json,md}.

Runs the app in-process through FastAPI's TestClient (no network hop), with a temporary user that is
removed afterwards. KPI and list timings are taken with the response cache cleared before every call,
so they are database timings, not cache hits.

    python scripts/api_benchmark.py --repeats 20
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import statistics
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("NEXUS_API_WARMUP", "0")
os.environ.setdefault("NEXUS_LOG_LEVEL", "WARNING")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from backend.app.core.cache import cache  # noqa: E402
from backend.app.core.ratelimit import limiter  # noqa: E402
from backend.app.database.session import get_engine  # noqa: E402
from backend.app.main import _warmup, create_app  # noqa: E402
from backend.app.services.auth import create_user  # noqa: E402

P = "/api/v1"
OUT = ROOT / "reports" / "phase13"


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, round(q * (len(xs) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=20)
    a = ap.parse_args()
    eng = get_engine()
    pw = secrets.token_urlsafe(18)
    user = create_user(eng, f"bench.{uuid.uuid4().hex[:8]}@test.invalid", pw, "analyst")
    try:
        t0 = time.perf_counter()
        _warmup()
        warm_s = round(time.perf_counter() - t0, 1)
        app = create_app(warmup=False)
        with TestClient(app) as c:
            tok = c.post(f"{P}/auth/login", data={"username": user["email"], "password": pw}).json()["access_token"]
            hd = {"Authorization": f"Bearer {tok}"}
            with eng.connect() as conn:
                sid = conn.execute(text("""SELECT p.shipment_id FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
                                           WHERE m.name = 'shipment_delay' ORDER BY random() LIMIT :n"""),
                                   {"n": a.repeats}).scalars().all()
            cases = [
                ("NFR-PERF-1", "KPIs, all", "GET", f"{P}/kpis", None, 1.5),
                ("NFR-PERF-1", "KPIs, filtered (Europe, 2017)", "GET", f"{P}/kpis?market=Europe&date_from=2017-01-01&date_to=2017-12-31", None, 1.5),
                ("NFR-PERF-1", "Shipments page, filtered and sorted", "GET", f"{P}/shipments?market=Europe&sort=-order_value", None, 1.5),
                ("NFR-PERF-1", "Suppliers page", "GET", f"{P}/suppliers", None, 1.5),
                ("NFR-PERF-1", "Inventory policy page", "GET", f"{P}/inventory/policy", None, 1.5),
                ("NFR-PERF-1", "Alerts page", "GET", f"{P}/alerts", None, 1.5),
                ("NFR-PERF-1", "Network graph", "GET", f"{P}/network/graph", None, 1.5),
                ("NFR-PERF-2", "Single shipment live score", "GET", "score", None, 0.3),
                ("NFR-PERF-4", "Agent question, rules only (no LLM)", "POST", f"{P}/agents/ask",
                 {"question": "Which suppliers are critical risk?", "use_llm": False}, 20.0),
            ]
            rows = []
            for nfr, name, method, url, body, target in cases:
                n = a.repeats if nfr != "NFR-PERF-4" else min(5, a.repeats)
                times, codes = [], set()
                for i in range(n):
                    cache.clear(); limiter.reset()
                    u = f"{P}/shipments/{sid[i % len(sid)]}/score" if url == "score" else url
                    t = time.perf_counter()
                    r = c.request(method, u, headers=hd, json=body)
                    times.append(time.perf_counter() - t)
                    codes.add(r.status_code)
                p95 = pct(times, 0.95)
                rows.append({"nfr": nfr, "endpoint": name, "method": method, "n": n, "status_codes": sorted(codes),
                             "p50_s": round(pct(times, 0.5), 3), "p95_s": round(p95, 3), "max_s": round(max(times), 3),
                             "target_p95_s": target, "meets_target": p95 <= target and codes == {200}})
            cache.clear()
            t = time.perf_counter(); c.get(f"{P}/kpis", headers=hd); cold = time.perf_counter() - t
            t = time.perf_counter(); c.get(f"{P}/kpis", headers=hd); hit = time.perf_counter() - t
    finally:
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM app.agent_traces WHERE user_role = 'analyst' AND question = 'Which suppliers are critical risk?' AND created_at > now() - interval '1 hour'"))
            conn.execute(text("DELETE FROM app.audit_logs WHERE user_id = :u"), {"u": user["user_id"]})
            conn.execute(text("DELETE FROM app.users WHERE user_id = :u"), {"u": user["user_id"]})
    res = {"generated_at": time.strftime("%Y-%m-%d %H:%M"), "repeats": a.repeats, "warmup_s": warm_s,
           "kpi_cache": {"uncached_s": round(cold, 3), "cached_s": round(hit, 4)}, "results": rows,
           "method": "in-process TestClient, response cache cleared before each call, local Postgres in Docker"}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "api_benchmark.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    md = ["# Phase 13 API latency", "", f"Generated {res['generated_at']}. {res['method']}. "
          f"Model and graph warm-up at start-up took {warm_s} s (done once per process, in the background).", "",
          "| Target | Endpoint | Calls | p50 (s) | p95 (s) | Target p95 (s) | Meets |", "| --- | --- | --- | --- | --- | --- | --- |"]
    md += [f"| {r['nfr']} | {r['endpoint']} | {r['n']} | {r['p50_s']} | {r['p95_s']} | {r['target_p95_s']} | "
           f"{'yes' if r['meets_target'] else 'NO'} |" for r in rows]
    md += ["", f"KPI response cache: {res['kpi_cache']['uncached_s']} s uncached, {res['kpi_cache']['cached_s']} s cached.",
           "Agent questions with Groq add one to three LLM calls; they are not timed here to save the free-tier quota."]
    (OUT / "api_benchmark.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    for r in rows:
        print(f"{r['nfr']:11} {r['endpoint']:42} p50 {r['p50_s']:6} p95 {r['p95_s']:6} target {r['target_p95_s']:5} "
              f"{'ok' if r['meets_target'] else 'MISS'} {r['status_codes']}")


if __name__ == "__main__":
    main()
