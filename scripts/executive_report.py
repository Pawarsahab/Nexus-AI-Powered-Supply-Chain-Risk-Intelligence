"""Generate the executive risk report (markdown + PDF) from the agents' tools (FR-G-6).

    python scripts/executive_report.py                # summary written by rules from the tables (default)
    python scripts/executive_report.py --llm-summary  # summary drafted by Groq, number-checked against the tables
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.agents import report  # noqa: E402
from backend.app.database.session import get_engine  # noqa: E402
from backend.app.rag.corpus import load_yaml  # noqa: E402
from backend.app.rag.llm import GroqClient  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-summary", action="store_true")
    a = ap.parse_args()
    cfg = load_yaml("agents.yaml")
    use_llm = a.llm_summary or cfg["report"].get("summary") == "llm"
    client = GroqClient(load_yaml("rag.yaml")) if use_llm else None
    eng = get_engine()
    rep = report.build(eng, cfg, client)
    md, pdf, tid = report.write(eng, rep, cfg)
    print(f"summary: {rep['summary_source']} ({len(rep['summary'])} bullets); sections: {len(rep['sections'])}; "
          f"trace {tid}")
    if rep["check_problems"]:
        print("summary check problems:", rep["check_problems"][:3])
    print(f"wrote {md}\nwrote {pdf}")


if __name__ == "__main__":
    main()
