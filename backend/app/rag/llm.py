"""Groq chat client (OpenAI-compatible endpoint), standard library only.

The key is read from the environment variable named in configs/rag.yaml (GROQ_API_KEY in .env). Without a
key the client reports itself unavailable and the answer layer falls back to extractive answers.
Retries are bounded (FR-G-5): at most `max_retries` extra attempts, only on rate limits and server errors.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from backend.app.core.config import ROOT  # noqa: F401  (loads .env)


class LLMUnavailable(RuntimeError):
    pass


@dataclass
class Completion:
    text: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None


def _seconds(header: str | None, default: float) -> float:
    """A retry-after header in seconds; it may also be missing or a date."""
    try:
        return max(0.0, float(header)) if header else default
    except ValueError:
        return default


class GroqClient:
    def __init__(self, cfg: dict):
        self.cfg = cfg["llm"]
        self.key = os.getenv(self.cfg["api_key_env"], "").strip()
        # time.monotonic() after which no call starts and no retry waits; set per question by usage.Metered
        self.deadline: float | None = None

    def _left(self) -> float:
        return float("inf") if self.deadline is None else self.deadline - time.monotonic()

    def _pause(self, seconds: float) -> None:
        if seconds >= self._left():
            raise LLMUnavailable("the time limit for this question was reached")
        time.sleep(seconds)

    @property
    def available(self) -> bool:
        return bool(self.key)

    def _post(self, payload: dict) -> dict:
        req = urllib.request.Request(
            self.cfg["base_url"].rstrip("/") + "/chat/completions", data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                     "User-Agent": "nexus-rag/1.0"}, method="POST")
        with urllib.request.urlopen(req, timeout=min(self.cfg["timeout_s"], max(1.0, self._left()))) as r:
            return json.loads(r.read().decode("utf-8"))

    def chat(self, messages: list[dict], model: str | None = None, max_tokens: int | None = None,
             **extra) -> Completion:
        """`extra` goes into the request body as is (e.g. response_format, reasoning_effort)."""
        if not self.available:
            raise LLMUnavailable(f"{self.cfg['api_key_env']} is not set")
        models = [model or self.cfg["model"], self.cfg.get("fallback_model")]
        last = None
        for m in [x for x in models if x]:
            for attempt in range(self.cfg["max_retries"] + 1):
                if self._left() <= 0:
                    raise LLMUnavailable(f"the time limit for this question was reached ({last or 'no call made'})")
                try:
                    d = self._post({"model": m, "messages": messages, "temperature": self.cfg["temperature"],
                                    "max_tokens": max_tokens or self.cfg["max_tokens"], **extra})
                    u = d.get("usage", {})
                    return Completion(d["choices"][0]["message"]["content"] or "", d.get("model", m),
                                      u.get("prompt_tokens"), u.get("completion_tokens"))
                except urllib.error.HTTPError as e:
                    last = f"HTTP {e.code} from {m}"
                    if e.code == 404 or e.code == 400:   # unknown or retired model: try the fallback model
                        break
                    if e.code not in (429, 500, 502, 503, 504):
                        raise LLMUnavailable(last) from e
                    wait = _seconds(e.headers.get("retry-after"), 2 ** attempt)
                    if e.code == 429 and wait > 60:      # daily quota used up: waiting won't help, try the fallback
                        last = f"HTTP 429 from {m} (quota, retry after {wait:.0f} s)"
                        break
                    if attempt < self.cfg["max_retries"]:
                        self._pause(min(wait, 20))
                except (OSError, http.client.HTTPException, ValueError, LookupError, TypeError) as e:
                    # no connection, a dropped one, or an answer that is not the expected JSON
                    last = f"{type(e).__name__} calling {m}"
                    if attempt < self.cfg["max_retries"]:
                        self._pause(2 ** attempt)
        raise LLMUnavailable(last or "no model answered")
