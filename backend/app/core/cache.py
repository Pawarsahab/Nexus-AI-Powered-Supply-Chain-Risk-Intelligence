"""Small TTL cache for read endpoints whose data only changes when a batch job runs (NFR-PERF-1).
Writes through the API that change cached data call `clear()`."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict


class TtlCache:
    def __init__(self, ttl_s: float, max_items: int = 512):
        self.ttl, self.max = ttl_s, max_items
        self._d: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get_or_set(self, key, fn):
        now = time.monotonic()
        with self._lock:
            hit = self._d.get(key)
            if hit and hit[0] > now:
                self._d.move_to_end(key)
                return hit[1]
        val = fn()
        with self._lock:
            self._d[key] = (now + self.ttl, val)
            self._d.move_to_end(key)
            while len(self._d) > self.max:
                self._d.popitem(last=False)
        return val

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


cache = TtlCache(300)
