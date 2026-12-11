"""Request counts, error counts and response times per endpoint, kept in memory for this API process
(NFR-OBS-1 has the permanent record: one JSON log line per request). Restarting the API clears them."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Mapping
from datetime import UTC, datetime


def percentile(xs: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, round(q * (len(s) - 1))))]


class RequestStats:
    def __init__(self, keep: int = 500):
        self.keep = keep
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.started = time.time()
            self._ms: dict = defaultdict(lambda: deque(maxlen=self.keep))
            self._codes: dict = defaultdict(lambda: defaultdict(int))

    def record(self, method: str, scope: Mapping, status: int, ms: float) -> None:
        # The matched template, never the raw path: ids would create one entry per row of data.
        path = getattr(scope.get("route"), "path", None) or "(no such path)"
        key = f"{method} {path.removeprefix('/api/v1')}"
        with self._lock:
            self._ms[key].append(ms)
            self._codes[key][status] += 1

    def snapshot(self) -> dict:
        with self._lock:
            rows = []
            for key, ms in self._ms.items():
                codes = self._codes[key]
                rows.append({"endpoint": key, "requests": sum(codes.values()),
                             "client_errors": sum(n for c, n in codes.items() if 400 <= c < 500),
                             "server_errors": sum(n for c, n in codes.items() if c >= 500),
                             "p50_ms": percentile(list(ms), 0.5), "p95_ms": percentile(list(ms), 0.95),
                             "max_ms": max(ms)})
            started = self.started
        rows.sort(key=lambda r: -(r["p95_ms"] or 0))
        return {"since": datetime.fromtimestamp(started, UTC).isoformat(timespec="seconds"),
                "requests": sum(r["requests"] for r in rows), "server_errors": sum(r["server_errors"] for r in rows),
                "endpoints": rows}


stats = RequestStats()
