"""Validated scenario requests (FR-I-1). A scenario is a name and one or more shocks; anything outside
the configured bounds or naming an unknown supplier, lane or carrier is refused before any model runs."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SupplierUnavailable(_S):
    type: Literal["supplier_unavailable"]
    supplier: str = Field(pattern=r"^(S-\d{3}|top_volume)$")


class DemandChange(_S):
    type: Literal["demand_change"]
    pct: float = Field(ge=-90, le=300)


class TransportCostChange(_S):
    type: Literal["transport_cost_change"]
    pct: float = Field(ge=-90, le=300)


class RouteUnavailable(_S):
    type: Literal["route_unavailable"]
    route: int | Literal["busiest_inbound"] | None = None
    carrier: str | None = Field(default=None, pattern=r"^CR-[A-Z]+$")

    @model_validator(mode="after")
    def one_target(self):
        if (self.route is None) == (self.carrier is None):
            raise ValueError("give exactly one of route or carrier")
        if isinstance(self.route, int) and self.route <= 0:
            raise ValueError("route must be a positive route_id")
        return self


class LeadTimeChange(_S):
    type: Literal["lead_time_change"]
    days: int = Field(ge=-30, le=120)
    supplier: str = Field(default="all", pattern=r"^(S-\d{3}|all)$")


Shock = Annotated[SupplierUnavailable | DemandChange | TransportCostChange | RouteUnavailable | LeadTimeChange,
                  Field(discriminator="type")]


class ScenarioSpec(_S):
    name: str = Field(min_length=1, max_length=120)
    shocks: list[Shock] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def no_repeats(self):
        kinds = [s.type for s in self.shocks]
        for k in ("demand_change", "transport_cost_change"):
            if kinds.count(k) > 1:
                raise ValueError(f"{k} may appear once")
        return self

    def params_hash(self, method_version: str) -> str:
        body = json.dumps({"shocks": [s.model_dump() for s in self.shocks], "v": method_version}, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()[:32]


def apply_limits(spec: ScenarioSpec, cfg: dict) -> None:
    lim = cfg["limits"]
    for s in spec.shocks:
        rng = {"demand_change": lim["demand_pct"], "transport_cost_change": lim["transport_pct"]}.get(s.type)
        if isinstance(s, DemandChange | TransportCostChange) and rng and not rng[0] <= s.pct <= rng[1]:
            raise ValueError(f"{s.type} pct must be within {rng}")
        if s.type == "lead_time_change" and not lim["lead_days"][0] <= s.days <= lim["lead_days"][1]:
            raise ValueError(f"lead_time_change days must be within {lim['lead_days']}")
