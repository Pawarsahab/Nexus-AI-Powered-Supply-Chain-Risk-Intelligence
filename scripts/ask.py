"""Ask the document library a question (Phase 10).

Usage:  python scripts/ask.py --role procurement_manager "What is the MOQ for product 502 from S-115?"
Needs GROQ_API_KEY in .env for generated answers; without it, the best passages are quoted with citations.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.rag.answer import ask  # noqa: E402
from backend.app.rag.corpus import load_yaml  # noqa: E402
from backend.app.rag.index import load_embedder  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("question")
    p.add_argument("--role", default="analyst")
    args = p.parse_args()
    cfg = load_yaml("rag.yaml")
    a = ask(get_engine(), args.question, args.role, cfg, load_embedder(cfg))
    print(f"[{a.status}{', ' + a.model if a.model else ''}, {a.latency_ms} ms]\n")
    print(a.answer)
    if a.citations:
        print("\nSources:")
        for c in a.citations:
            print(f"  {c['tag']}: {c['doc_id']}, section \"{c['section']}\" (chunk {c['chunk_id']})")
    for f in a.flags:
        print(f"note: {f}")


if __name__ == "__main__":
    main()
