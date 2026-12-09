"""Evaluate the NEXUS agents (Phase 11) and write reports/phase11/agent_report.md.

    python scripts/evaluate_agents.py              # rules-only run, then a Groq run paced for the free tier
    python scripts/evaluate_agents.py --rules-only
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from backend.app.agents import evaluate  # noqa: E402
from backend.app.agents.agent_report import write  # noqa: E402
from backend.app.database.session import get_engine  # noqa: E402
from backend.app.rag.corpus import load_yaml  # noqa: E402
from backend.app.rag.llm import GroqClient  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rules-only", action="store_true")
    ap.add_argument("--pause", type=float, default=None)
    a = ap.parse_args()
    cfg = load_yaml("agents.yaml")
    eng = get_engine()
    frames = [evaluate.run(eng, cfg, None, 0, "rules")]
    if not a.rules_only:
        client = GroqClient(load_yaml("rag.yaml"))
        if not client.available:
            print("GROQ_API_KEY not set: Groq run skipped")
        else:
            pause = cfg["evaluation"]["pause_s"] if a.pause is None else a.pause
            frames.append(evaluate.run(eng, cfg, client, pause, "groq"))
    df = pd.concat(frames, ignore_index=True)
    summ = evaluate.summarize(df)
    out = Path(__file__).resolve().parents[1] / cfg["report"]["out_dir"]
    write(out, df, summ, cfg)
    print(summ.to_string(index=False))
    print(f"report {out / 'agent_report.md'}")


if __name__ == "__main__":
    main()
