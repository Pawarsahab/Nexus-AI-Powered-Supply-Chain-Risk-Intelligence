"""Chunking, local embeddings and the pgvector index.

Groq (the chosen LLM provider) offers no embedding model, so dense vectors are computed locally: TF-IDF over
word 1-2 grams followed by truncated SVD (latent semantic analysis). It needs no download and no API key, is
deterministic, and is fitted only on the document chunks (never on evaluation questions). The `Embedder`
interface lets a neural embedder replace it later without touching retrieval.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import Normalizer
from sqlalchemy import Engine, text

from backend.app.rag.corpus import ROOT, Doc


@dataclass
class Chunk:
    doc_id: str
    ordinal: int
    section: str
    content: str

    @property
    def n_words(self) -> int:
        return len(self.content.split())


def _split_section(body: str, max_words: int) -> list[str]:
    """Split one section on paragraph boundaries; long tables are split by rows with the header repeated."""
    out: list[str] = []
    cur: list[str] = []

    def flush():
        if cur:
            out.append("\n\n".join(cur).strip())
            cur.clear()

    for block in [b for b in re.split(r"\n\s*\n", body.strip()) if b.strip()]:
        lines = block.splitlines()
        if lines[0].startswith("|") and len(block.split()) > max_words:
            flush()
            head, rows = lines[:2], lines[2:]
            part: list[str] = []
            for r in rows:
                if part and len(" ".join(head + part + [r]).split()) > max_words:
                    out.append("\n".join(head + part))
                    part = []
                part.append(r)
            if part:
                out.append("\n".join(head + part))
            continue
        if cur and len(" ".join(cur + [block]).split()) > max_words:
            flush()
        cur.append(block)
    flush()
    return out


def chunk(doc: Doc, max_words: int) -> list[Chunk]:
    """One or more chunks per `## ` section. The banner and title go into a first 'overview' chunk."""
    parts = re.split(r"^## ", doc.body, flags=re.M)
    chunks, n = [], 0
    # The SYNTHETIC banner is the same in every file; it stays in the files and in rag.documents.data_origin,
    # but is left out of the chunks so that 50 identical copies do not compete in search.
    head = "\n".join(l for l in parts[0].strip().splitlines() if not l.startswith("> ")).strip()
    if head:
        chunks.append(Chunk(doc.doc_id, n, "Overview", head)); n += 1
    for p in parts[1:]:
        title, _, body = p.partition("\n")
        for piece in _split_section(body, max_words):
            chunks.append(Chunk(doc.doc_id, n, title.strip(), piece)); n += 1
    return chunks


def chunk_text_for_embedding(title: str, c: Chunk) -> str:
    return f"{title}. {c.section}. {c.content}"


_TOKEN = re.compile(r"(?u)\b[\w.-]+\b")


def tokens(s: str) -> list[str]:
    """Lower-case word tokens with a light plural strip (claims -> claim), as Postgres' stemmer does for
    the lexical side. Codes such as S-115 or CT-S115-P502 are kept whole."""
    out = []
    for w in _TOKEN.findall(s.lower()):
        w = w.strip(".")
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss") and w.isalpha():
            w = w[:-1]
        if w:
            out.append(w)
    return out


class LsaEmbedder:
    name = "lsa"

    def __init__(self, dims: int, min_df: int = 1, seed: int = 42):
        self.dims, self.min_df, self.seed = dims, min_df, seed
        self.pipe: Any = None            # a scikit-learn pipeline after fit()

    def fit(self, texts: list[str]) -> LsaEmbedder:
        k = min(self.dims, len(texts) - 1)
        self.pipe = make_pipeline(
            TfidfVectorizer(ngram_range=(1, 2), min_df=self.min_df, sublinear_tf=True, tokenizer=tokens,
                            token_pattern=None, lowercase=False),
            TruncatedSVD(n_components=k, random_state=self.seed),
            Normalizer(copy=False))
        self.pipe.fit(texts)
        return self

    def encode(self, texts: list[str]) -> np.ndarray:
        v = self.pipe.transform(texts)
        if v.shape[1] < self.dims:                       # pad to the column width of rag.chunks.embedding
            v = np.hstack([v, np.zeros((v.shape[0], self.dims - v.shape[1]))])
        return v.astype(np.float32)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"dims": self.dims, "min_df": self.min_df, "seed": self.seed, "pipe": self.pipe}, path)

    @classmethod
    def load(cls, path: Path) -> LsaEmbedder:
        d = joblib.load(path)
        e = cls(d["dims"], d["min_df"], d["seed"])
        e.pipe = d["pipe"]
        return e


def load_embedder(cfg: dict) -> LsaEmbedder:
    return LsaEmbedder.load(ROOT / cfg["embedding"]["artifact"])


def vec_literal(v: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def ingest(engine: Engine, docs: list[Doc], cfg: dict) -> dict:
    """Rebuild the library: documents, chunks and embeddings, in one transaction."""
    import json
    chunks = {d.doc_id: chunk(d, cfg["chunking"]["max_words"]) for d in docs}
    titles = {d.doc_id: d.title for d in docs}
    flat = [c for cs in chunks.values() for c in cs]
    texts = [chunk_text_for_embedding(titles[c.doc_id], c) for c in flat]
    e = cfg["embedding"]
    emb = LsaEmbedder(e["dims"], e["min_df"], cfg["seed"]).fit(texts)
    emb.save(ROOT / e["artifact"])
    vecs = emb.encode(texts)
    out_dir = cfg["corpus"]["out_dir"]
    with engine.begin() as c:
        c.execute(text("DELETE FROM rag.documents"))
        c.execute(text("""INSERT INTO rag.documents (doc_id, title, doc_type, supplier_id, carrier_id, access_roles,
                                                     source_path, sha256, facts, method_version)
                          VALUES (:doc_id, :title, :doc_type, :supplier_id, :carrier_id, :access_roles, :source_path,
                                  :sha256, CAST(:facts AS jsonb), :mv)"""),
                  [dict(doc_id=d.doc_id, title=d.title, doc_type=d.doc_type, supplier_id=d.supplier_id,
                        carrier_id=d.carrier_id, access_roles=d.access_roles,
                        source_path=f"{out_dir}/{d.doc_id}.md", sha256=d.sha256,
                        facts=json.dumps(d.facts), mv=cfg["method_version"]) for d in docs])
        c.execute(text("""INSERT INTO rag.chunks (doc_id, ordinal, doc_title, section, content, n_words, embedding,
                                                  embedder)
                          VALUES (:doc_id, :ordinal, :doc_title, :section, :content, :n_words, CAST(:emb AS vector), :embedder)"""),
                  [dict(doc_id=ch.doc_id, ordinal=ch.ordinal, doc_title=titles[ch.doc_id], section=ch.section, content=ch.content,
                        n_words=ch.n_words, emb=vec_literal(v), embedder=f"{emb.name}-{e['dims']}")
                   for ch, v in zip(flat, vecs)])
    from backend.app.rag.retrieve import reset_cache
    reset_cache()
    return {"documents": len(docs), "chunks": len(flat), "max_chunk_words": max(ch.n_words for ch in flat),
            "embedding_rank": int(emb.pipe.named_steps["truncatedsvd"].n_components),
            "explained_variance": round(float(emb.pipe.named_steps["truncatedsvd"].explained_variance_ratio_.sum()), 4)}
