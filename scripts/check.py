"""Run every automatic check of the project and write reports/phase15/checks.json.

    python scripts/check.py              # about 10 minutes; needs the database
    python scripts/check.py --quick      # lint, types and traceability only, about 2 minutes
    python scripts/check.py --browser    # also the Playwright tests (builds the website first)

The output of each check is kept in reports/phase15/logs/. Exit code 1 when a check fails.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports" / "phase15"
MIN_COVERAGE = 70                                   # NFR-MAINT-2
SERVICES = ("backend/app/services", "backend/app/api", "backend/app/analytics", "backend/app/agents", "backend/app/alerts",
            "backend/app/core", "backend/app/graph", "backend/app/monitoring", "backend/app/optimization", "backend/app/rag",
            "backend/app/simulation", "backend/app/database", "backend/app/schemas")


# Known faults without a fixed release. Reviewed 2026-12-11: orjson is installed and loaded by langsmith and langgraph-sdk,
# but a complete analyst run made no call to it, and the API does not use it for its responses. LangSmith tracing must stay
# off (no LANGSMITH_* variables) while this holds. Remove an entry when a fixed release is out.
ACCEPTED = ["PYSEC-2026-4403", "PYSEC-2026-4404", "PYSEC-2026-4405", "PYSEC-2026-4406"]


def coverage(path: Path) -> dict:
    """Share of lines run by the tests, per package. Report writers are counted: leaving them out would flatter the result."""
    packages: dict = defaultdict(lambda: [0, 0])
    for name, f in json.loads(path.read_text(encoding="utf-8"))["files"].items():
        key = "/".join(Path(name).as_posix().split("/")[:3] if name.startswith("backend") else Path(name).as_posix().split("/")[:2])
        packages[key][0] += f["summary"]["covered_lines"]
        packages[key][1] += f["summary"]["num_statements"]
    rows = {k: {"lines": n, "covered_pct": round(100 * c / n, 1)} for k, (c, n) in sorted(packages.items()) if n}
    c, n = (sum(packages[k][i] for k in SERVICES) for i in (0, 1))
    ml = [sum(v[i] for k, v in packages.items() if k.startswith("ml/")) for i in (0, 1)]
    return {"services_and_analytics_pct": round(100 * c / n, 1), "ml_pct": round(100 * ml[0] / ml[1], 1), "target_pct": MIN_COVERAGE,
            "packages": rows}


def summary_line(out: str) -> str:
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", x).strip() for x in out.splitlines()]
    hit = [x for x in lines if re.search(r"\d+ (passed|failed)|no issues found|errors? in|All checks passed|vulnerabilit|requirements, every", x)]
    return (hit or [x for x in lines if x] or ["no output"])[-1][:200]


def main() -> None:
    sys.stdout.reconfigure(errors="replace")       # a Windows console cannot print every character the tools use
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--browser", action="store_true")
    a = ap.parse_args()
    py, npm, npx = sys.executable, shutil.which("npm") or "npm", shutil.which("npx") or "npx"
    cov, web = Path(tempfile.mkdtemp()) / "coverage.json", ROOT / "frontend"
    checks = [("ruff", [py, "-m", "ruff", "check", "."], ROOT), ("mypy", [py, "-m", "mypy"], ROOT),
              ("requirements", [py, "scripts/traceability.py"], ROOT)]
    if not a.quick:
        checks += [("backend tests", [py, "-m", "pytest", "-o", "addopts=", "-q", "-W", "ignore", "--cov", f"--cov-report=json:{cov}"], ROOT),
                   ("website tests", [npm, "test"], web), ("website types", [npm, "run", "typecheck"], web),
                   ("website lint", [npm, "run", "lint"], web),
                   ("python packages", [py, "-m", "pip_audit", "--progress-spinner", "off", *(x for v in ACCEPTED for x in ("--ignore-vuln", v))], ROOT),
                   ("website packages", [npm, "audit", "--omit=dev"], web)]
    if a.browser:
        checks += [("website build", [npm, "run", "build"], web), ("browser tests", [npx, "playwright", "test", "--trace", "off"], web)]
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
    report = OUT / "checks.json"
    res = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {"checks": {}}
    failed = []
    for name, cmd, cwd in checks:
        t = time.perf_counter()
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = r.stdout + r.stderr
        (OUT / "logs" / f"{name.replace(' ', '_')}.txt").write_text(out, encoding="utf-8")
        ok = r.returncode == 0
        if name == "backend tests" and cov.exists():
            res["coverage"] = coverage(cov)
            ok = ok and res["coverage"]["services_and_analytics_pct"] >= MIN_COVERAGE
        res["checks"][name] = {"ok": ok, "result": summary_line(out), "seconds": round(time.perf_counter() - t),
                               "at": datetime.now(UTC).isoformat(timespec="seconds")}
        print(f"{'ok  ' if ok else 'FAIL'} {name:18} {res['checks'][name]['result']}", flush=True)
        failed += [] if ok else [name]
        report.write_text(json.dumps(res, indent=1), encoding="utf-8")
    if "coverage" in res and not a.quick:
        print(f"coverage of services and analytics {res['coverage']['services_and_analytics_pct']}% (target {MIN_COVERAGE}%), ml {res['coverage']['ml_pct']}%")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
