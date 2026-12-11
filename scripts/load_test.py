"""Load and speed test against a real API server (Phase 15): NFR-PERF-1 to NFR-PERF-4.

    python scripts/load_test.py                       # 10 people for 60 s, then 25
    python scripts/load_test.py --people 5 --seconds 30

Starts its own server on port 8011 and stops it at the end, so a running NEXUS is left alone. Temporary users
(one per person, removed afterwards) open pages the way the website does: several requests at once, then a pause
to read. Each person comes from their own address, as they would in real use. Batch scoring is timed with a batch that is
deleted afterwards; optimisation with a what-if run that is not stored; AI answers come from the Groq evaluation.
Writes reports/phase15/load_test.json.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from backend.app.core.request_stats import percentile
from backend.app.database.session import get_engine
from backend.app.services.auth import create_user

BASE = "http://127.0.0.1:8011/api/v1"
OUT = ROOT / "reports" / "phase15" / "load_test.json"
# What each page of the website asks for when it opens.
PAGES = {
    "Overview": ["/kpis", "/kpis/trend?grain=month", "/kpis/regions", "/alerts?page_size=10&status=open"],
    "Shipments": ["/kpis", "/shipments?page_size=25&sort=-delay_probability", "/shipments?market=Europe&sort=-order_value"],
    "Shipment": ["/shipments/77204", "/shipments/77204/score"],
    "Suppliers": ["/suppliers", "/kpis?supplier_id=15"],
    "Inventory": ["/kpis", "/inventory/policy?page_size=25&sort=-stockout_probability", "/monitoring/models?model=demand_forecast"],
    "Network": ["/network/graph"],
    "Alerts": ["/alerts?page_size=25"],
    "Models": ["/models", "/monitoring/models"],
}


def call(path: str, token: str | None, ip: str, data: bytes | None = None, form: bool = False) -> tuple[int, float, bytes]:
    req = urllib.request.Request(BASE + path, data=data, headers={"X-Forwarded-For": ip})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data:
        req.add_header("Content-Type", "application/x-www-form-urlencoded" if form else "application/json")
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, status = e.read(), e.code
    except OSError:
        body, status = b"", 0
    return status, time.perf_counter() - t, body


def login(u: dict, ip: str) -> str:
    form = urllib.parse.urlencode({"username": u["email"], "password": u["password"]}).encode()
    status, _, body = call("/auth/login", None, ip, form, form=True)
    if status != 200:
        raise SystemExit(f"test login failed with {status}")
    return json.loads(body)["access_token"]


def browse(people: list[tuple[str, str]], seconds: float) -> dict:
    """Everyone opens random pages until the time is up."""
    lock, calls, pages = threading.Lock(), defaultdict(list), defaultdict(list)
    codes: dict[int, int] = defaultdict(int)
    stop = time.perf_counter() + seconds

    def person(i: int, token: str, ip: str) -> None:
        rnd = random.Random(i)
        with ThreadPoolExecutor(6) as tabs:          # a browser asks for a page's data in parallel
            while time.perf_counter() < stop:
                name = rnd.choice(list(PAGES))
                t = time.perf_counter()
                res = list(tabs.map(lambda p: (p, *call(p, token, ip)[:2]), PAGES[name]))
                took = time.perf_counter() - t
                with lock:
                    pages[name].append(took)
                    for p, status, s in res:
                        codes[status] += 1
                        calls[p.split("?")[0].replace("/77204", "/{id}")].append(s)
                time.sleep(rnd.uniform(1.0, 3.0))

    ts = [threading.Thread(target=person, args=(i, *p)) for i, p in enumerate(people)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    row = lambda xs: {"n": len(xs), "p50_s": round(percentile(xs, 0.5), 3), "p95_s": round(percentile(xs, 0.95), 3),
                      "max_s": round(max(xs), 3)}
    n = sum(codes.values())
    return {"people": len(people), "seconds": seconds, "requests": n, "requests_per_second": round(n / seconds, 1),
            "status_codes": {str(k): v for k, v in sorted(codes.items())}, "endpoints": {k: row(v) for k, v in sorted(calls.items())},
            "pages": {k: row(v) for k, v in sorted(pages.items())}}


def batch(engine) -> dict:
    """NFR-PERF-2: score and store every shipment of 2017 and 2018, then remove the batch."""
    from ml.shipment_delay import scoring
    bid = f"speedtest-{uuid.uuid4().hex[:8]}"
    scoring.REPORT_DIR, log = Path(tempfile.mkdtemp()), scoring._log_batch_to_mlflow
    scoring._log_batch_to_mlflow = lambda *a: None
    try:
        t = time.perf_counter()
        s = scoring.run_batch(engine, "shipment_delay", "2017-01-01", "2018-02-01", bid)
        return {"shipments": s["scored"], "seconds": round(time.perf_counter() - t, 1), "target_s": 300}
    finally:
        scoring._log_batch_to_mlflow = log
        with engine.begin() as c:
            c.execute(text("DELETE FROM ml.risk_predictions WHERE batch_id = :b"), {"b": bid})


def optimisation(engine) -> dict:
    """NFR-PERF-3: the slowest stored solve, and a new what-if run that solves purchasing and routing again."""
    from backend.app.optimization import solver
    from backend.app.simulation.run import simulate
    times, solve = [], solver._solve

    def timed(*a, **k):
        t0 = time.perf_counter()
        try:
            return solve(*a, **k)
        finally:
            times.append(time.perf_counter() - t0)
    with engine.connect() as c:
        n, slow = c.execute(text("SELECT count(*), max(solve_seconds)::float FROM analytics.optimization_runs")).one()
    t = time.perf_counter()
    solver._solve = timed
    try:
        r = simulate(engine, {"name": "speed test", "shocks": [{"type": "demand_change", "pct": 17}]}, reuse=False, persist=False)
    finally:
        solver._solve = solve
    return {"stored_runs": n, "slowest_stored_solve_s": slow, "what_if_s": round(time.perf_counter() - t, 1),
            "what_if_solves": len(times), "what_if_slowest_solve_s": round(max(times), 1), "what_if_status": r["status"], "target_s": 60}


def ai() -> dict | None:
    """NFR-PERF-4: response times of the Groq evaluation, split by how many data lookups the question needed."""
    f = ROOT / "reports" / "phase15" / "agent_independent.json"
    if not f.exists():
        return None
    rows = json.loads(f.read_text(encoding="utf-8"))["rows"]
    out = {}
    for name, keep, target in (("simple", lambda r: len(r["tools"]) <= 1, 20), ("complex", lambda r: len(r["tools"]) > 1, 60)):
        s = [r["ms"] / 1000 for r in rows if keep(r)]
        if s:
            out[name] = {"n": len(s), "p50_s": round(percentile(s, 0.5), 1), "p95_s": round(percentile(s, 0.95), 1),
                         "max_s": round(max(s), 1), "target_p95_s": target}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--people", type=int, nargs="+", default=[10, 25])
    ap.add_argument("--seconds", type=float, default=60)
    a = ap.parse_args()
    engine, users = get_engine(), []
    env = {**os.environ, "PYTHONPATH": str(ROOT), "NEXUS_LOG_LEVEL": "WARNING", "NEXUS_API_WARMUP": "1", "NEXUS_TRACE_SOURCE": "test"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8011",
                               "--log-level", "warning"], cwd=ROOT, env=env)
    res: dict = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "load": []}
    try:
        t = time.perf_counter()
        while call("/health", None, "10.0.0.1")[0] != 200:
            if server.poll() is not None or time.perf_counter() - t > 90:
                raise SystemExit("the test server did not start")
            time.sleep(0.5)
        res["server_start_s"] = round(time.perf_counter() - t, 1)
        for _i in range(max(a.people)):
            pw = secrets.token_urlsafe(18)
            users.append({**create_user(engine, f"load.{uuid.uuid4().hex[:10]}@test.invalid", pw, "analyst"), "password": pw})
        people = [(login(u, f"10.1.0.{i + 1}"), f"10.1.0.{i + 1}") for i, u in enumerate(users)]
        call("/shipments/77204/score", people[0][0], people[0][1])      # waits until the models are loaded
        for n in a.people:
            r = browse(people[:n], a.seconds)
            res["load"].append(r)
            print(f"{n} people: {r['requests']} requests, {r['requests_per_second']}/s, codes {r['status_codes']}")
            for k, v in r["endpoints"].items():
                print(f"   {k:28} n={v['n']:5} p50 {v['p50_s']:6} p95 {v['p95_s']:6} max {v['max_s']:6}")
    finally:
        server.terminate()
        server.wait(20)
        with engine.begin() as c:
            ids = [u["user_id"] for u in users]
            c.execute(text("DELETE FROM app.audit_logs WHERE user_id = ANY(:u)"), {"u": ids})
            c.execute(text("DELETE FROM app.users WHERE user_id = ANY(:u)"), {"u": ids})
    res |= {"batch_scoring": batch(engine), "optimisation": optimisation(engine), "ai_answers": ai()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("batch_scoring", "optimisation", "ai_answers")}))


if __name__ == "__main__":
    main()
