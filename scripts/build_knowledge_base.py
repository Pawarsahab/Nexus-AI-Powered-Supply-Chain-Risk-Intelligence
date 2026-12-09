"""Phase 10: generate the synthetic document library, chunk it, embed it and load it into rag.* tables.

Usage (from the repo root, venv active):  python scripts/build_knowledge_base.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.rag import corpus, index  # noqa: E402


def main() -> None:
    t0 = time.time()
    cfg = corpus.load_yaml("rag.yaml")
    engine = get_engine()
    docs = corpus.build(engine, cfg)
    corpus.write(docs, ROOT / cfg["corpus"]["out_dir"])
    stats = index.ingest(engine, docs, cfg)
    kinds = {}
    for d in docs:
        kinds[d.doc_type] = kinds.get(d.doc_type, 0) + 1
    print(f"documents: {stats['documents']} ({', '.join(f'{v} {k}' for k, v in sorted(kinds.items()))})")
    print(f"chunks: {stats['chunks']} (largest {stats['max_chunk_words']} words); "
          f"LSA rank {stats['embedding_rank']}, variance kept {stats['explained_variance']:.1%}")
    print(f"written to {cfg['corpus']['out_dir']}/ and rag.documents / rag.chunks ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
