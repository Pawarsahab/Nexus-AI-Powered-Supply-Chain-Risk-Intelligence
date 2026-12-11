"""Counts the tokens and estimated cost of one question and stops it at a budget (NFR-OBS-2, NFR-COST-1).

`Metered` wraps any LLM client. Once the question has used its budget, further calls raise LLMUnavailable, so
the caller falls back to its rule or template path, the same way it does when Groq is down.
"""

from __future__ import annotations

import os
import time
from functools import lru_cache
from typing import Any

import yaml

from backend.app.core.config import ROOT
from backend.app.rag.llm import Completion, LLMUnavailable


@lru_cache
def budget_config() -> dict:
    return yaml.safe_load((ROOT / "configs" / "monitoring.yaml").read_text(encoding="utf-8"))["llm"]


def cost_usd(model: str | None, prompt: int, completion: int, prices: dict) -> float | None:
    """None when the model has no listed price, so an unknown cost is never shown as zero."""
    p = prices.get(model or "")
    return None if p is None else (prompt * p["prompt"] + completion * p["completion"]) / 1e6


def default_source() -> str:
    """Who is asking: 'user', unless the process says otherwise (the test suite sets NEXUS_TRACE_SOURCE=test)."""
    return os.getenv("NEXUS_TRACE_SOURCE", "user")


class Metered:
    def __init__(self, client: Any, cfg: dict | None = None):
        self.client, self.cfg = client, cfg or budget_config()
        self.prompt_tokens = self.completion_tokens = self.calls = self.errors = 0
        self.cost: float | None = 0.0
        self.exceeded = False
        if hasattr(client, "deadline"):      # one time limit for all model calls of this question, retries included
            client.deadline = time.monotonic() + self.cfg["max_seconds_per_question"]

    @property
    def available(self) -> bool:
        return bool(getattr(self.client, "available", False))

    @property
    def tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def _over(self) -> bool:
        return (self.tokens >= self.cfg["max_tokens_per_question"]
                or (self.cost or 0.0) >= self.cfg["max_cost_usd_per_question"])

    def chat(self, messages: list[dict], model: str | None = None, max_tokens: int | None = None,
             **extra) -> Completion:
        if self._over():
            self.exceeded = True
            raise LLMUnavailable("this question has used its token budget")
        given = {k: v for k, v in (("model", model), ("max_tokens", max_tokens)) if v is not None}
        try:
            c = self.client.chat(messages, **given, **extra)
        except LLMUnavailable:
            self.errors += 1
            raise
        self.calls += 1
        p, o = c.prompt_tokens or 0, c.completion_tokens or 0
        self.prompt_tokens += p
        self.completion_tokens += o
        step = cost_usd(c.model, p, o, self.cfg["price_per_million"])
        self.cost = None if step is None or self.cost is None else self.cost + step
        return c

    def columns(self) -> dict:
        """Values for the usage columns. Tokens are NULL when no model was called."""
        used = self.calls > 0
        return {"prompt_tokens": self.prompt_tokens if used else None,
                "completion_tokens": self.completion_tokens if used else None,
                "est_cost_usd": round(self.cost, 6) if used and self.cost is not None else None}


def meter(client: Any) -> Metered:
    return client if isinstance(client, Metered) else Metered(client)
