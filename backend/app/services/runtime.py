"""Objects that are expensive to build and the same for every request: the delay model and its
feature table, the network graph, the knowledge-base embedder and the configs. Built on first use,
once per process, behind a lock."""

from __future__ import annotations

import threading
from functools import lru_cache

from sqlalchemy import Engine

_lock = threading.Lock()
_state: dict = {}


def _once(key: str, build):
    if key in _state:
        return _state[key]
    with _lock:
        if key not in _state:
            _state[key] = build()
    return _state[key]


def reset() -> None:
    with _lock:
        _state.clear()


def delay_model(engine: Engine, name: str = "shipment_delay"):
    from ml.shipment_delay.registry import load
    return _once(f"model:{name}", lambda: load(engine, name))


def delay_features(engine: Engine):
    """The Phase 5 feature table for all shipments (built from the database once per process)."""
    from ml.shipment_delay.features import build_dataset, load_config
    return _once("delay_features", lambda: build_dataset(engine, load_config()).set_index("shipment_id", drop=False))


def network(engine: Engine):
    from backend.app.graph.network import build_graph, load_config, load_inputs

    def build():
        cfg = load_config()
        inp = load_inputs(engine, cfg)
        return {"cfg": cfg, "inputs": inp, "graph": build_graph(inp)}
    return _once("network", build)


def embedder():
    from backend.app.rag.index import load_embedder
    return _once("embedder", lambda: load_embedder(config("rag.yaml")))


@lru_cache
def config(name: str) -> dict:
    from backend.app.rag.corpus import load_yaml
    return load_yaml(name)
