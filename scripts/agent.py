"""Ask the NEXUS agents a question.

    python scripts/agent.py --role procurement_manager "Which suppliers are critical risk and what should we do?"
    python scripts/agent.py --no-llm "What is our on-time delivery rate?"     # rules + template, no Groq
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.agents.graph import run_agent  # noqa: E402
from backend.app.database.session import get_engine  # noqa: E402
from backend.app.rag.corpus import load_yaml  # noqa: E402
from backend.app.rag.llm import GroqClient  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--role", default="executive")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--trace", action="store_true", help="print the tool steps")
    a = ap.parse_args()
    cfg = load_yaml("agents.yaml")
    client = None if a.no_llm else GroqClient(load_yaml("rag.yaml"))
    s = run_agent(get_engine(), a.question, a.role, cfg, client)
    print(s["answer"])
    print(f"\n[{s['status']} | task {s.get('task_type')} ({s.get('classified_by')}) | tools {s.get('tool_calls')} | "
          f"LLM calls {s.get('llm_calls')} | {s['latency_ms']} ms | trace {s['trace_id']}]")
    if a.trace:
        for st in s.get("steps", []):
            print(" ", st.get("agent"), st["tool"], st["args"], st["status"], st.get("error", ""))
        for n in s.get("notes", []):
            print("  note:", n)


if __name__ == "__main__":
    main()
