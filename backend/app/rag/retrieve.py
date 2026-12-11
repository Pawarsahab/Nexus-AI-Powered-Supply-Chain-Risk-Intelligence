"""Retrieval: BM25 over Postgres-stemmed lexemes, pgvector cosine search and reciprocal rank fusion.

Access control is applied inside the SQL (the caller's role must be in the document's access_roles), so text
a role may not read never leaves the database.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from sqlalchemy import Engine, text

from backend.app.rag.index import LsaEmbedder, vec_literal

_COLS = "c.chunk_id, c.doc_id, d.title, d.doc_type, c.section, c.content"


@dataclass
class Hit:
    chunk_id: int
    doc_id: str
    title: str
    doc_type: str
    section: str
    content: str
    score: float
    lexical_rank: int | None = None
    dense_rank: int | None = None
    cosine: float | None = None


_BM25: dict | None = None
_FIELD_BOOST = {"A": 3.0, "B": 2.0, "C": 1.0, "D": 1.0}     # title, section, -, body


def _bm25_index(engine: Engine) -> dict:
    """Term frequencies per chunk from the stored tsvector (Postgres stemming), cached until `reset_cache`.

    Postgres' ts_rank_cd has no inverse document frequency, so a word found in every contract ("supplier",
    "order") counts as much as the one word that identifies the answer. BM25 weights each term by its rarity.
    Title and section occurrences count 3x and 2x.
    """
    global _BM25
    with engine.connect() as c:                       # rebuild when the library has changed
        stamp = tuple(c.execute(text("SELECT count(*), max(chunk_id) FROM rag.chunks")).one())
    if _BM25 is None or _BM25["stamp"] != stamp:
        _BM25 = None
        with engine.connect() as c:
            rows = c.execute(text("""SELECT c.chunk_id, u.lexeme, u.weights
                                     FROM rag.chunks c, unnest(c.tsv) AS u""")).all()
        tf: dict[int, dict[str, float]] = {}
        for cid, lex, weights in rows:
            tf.setdefault(cid, {})[lex] = sum(_FIELD_BOOST[w] for w in weights)
        df: dict[str, int] = {}
        for terms in tf.values():
            for t in terms:
                df[t] = df.get(t, 0) + 1
        n = len(tf)
        _BM25 = {"stamp": stamp, "tf": tf, "len": {c: sum(t.values()) for c, t in tf.items()}, "n": n,
                 "idf": {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}}
        _BM25["avglen"] = sum(_BM25["len"].values()) / max(n, 1)
    return _BM25


def reset_cache() -> None:
    global _BM25
    _BM25 = None


def query_terms(engine: Engine, question: str) -> list[str]:
    with engine.connect() as c:
        return sorted(set(c.execute(text("SELECT unnest(tsvector_to_array(to_tsvector('english', :q)))"),
                                    {"q": question}).scalars().all()))


def lexical(engine: Engine, question: str, role: str, n: int, k1: float = 1.2, b: float = 0.75) -> list[Hit]:
    """BM25 over the chunks the role may read; the text itself is fetched with the same role filter."""
    terms = query_terms(engine, question)
    if not terms:
        return []
    ix = _bm25_index(engine)
    with engine.connect() as c:
        allowed = set(c.execute(text("""SELECT c.chunk_id FROM rag.chunks c JOIN rag.documents d USING (doc_id)
                                        WHERE :role = ANY(d.access_roles)"""), {"role": role}).scalars().all())
    scores = []
    for cid in allowed:
        f, ln = ix["tf"].get(cid, {}), ix["len"].get(cid, 0)
        s = sum(ix["idf"][t] * f[t] * (k1 + 1) / (f[t] + k1 * (1 - b + b * ln / ix["avglen"])) for t in terms if t in f)
        if s > 0:
            scores.append((s, cid))
    scores.sort(key=lambda x: (-x[0], x[1]))
    top = scores[:n]
    if not top:
        return []
    with engine.connect() as c:
        rows = {r["chunk_id"]: r for r in c.execute(text(f"""
            SELECT {_COLS} FROM rag.chunks c JOIN rag.documents d USING (doc_id)
            WHERE c.chunk_id = ANY(:ids) AND :role = ANY(d.access_roles)"""),
            {"ids": [cid for _, cid in top], "role": role}).mappings().all()}
    return [Hit(**rows[cid], score=s, lexical_rank=i + 1) for i, (s, cid) in enumerate(top) if cid in rows]


def dense(engine: Engine, question: str, role: str, n: int, emb: LsaEmbedder) -> list[Hit]:
    v = vec_literal(emb.encode([question])[0])
    sql = text(f"""
        SELECT {_COLS}, 1 - (c.embedding <=> CAST(:v AS vector)) AS score
        FROM rag.chunks c JOIN rag.documents d USING (doc_id)
        WHERE :role = ANY(d.access_roles)
        ORDER BY c.embedding <=> CAST(:v AS vector), c.chunk_id LIMIT :n""")
    with engine.connect() as c:
        rows = c.execute(sql, {"v": v, "role": role, "n": n}).mappings().all()
    return [Hit(**r, dense_rank=i + 1, cosine=float(r["score"])) for i, r in enumerate(rows)]


def fuse(lists: list[list[Hit]], k: int, rrf_k: int) -> list[Hit]:
    """Reciprocal rank fusion: score = sum over retrievers of 1 / (rrf_k + rank)."""
    by: dict[int, Hit] = {}
    for hits in lists:
        for rank, h in enumerate(hits, start=1):
            cur = by.get(h.chunk_id)
            if cur is None:
                cur = by[h.chunk_id] = Hit(**{**h.__dict__, "score": 0.0})
            cur.score += 1.0 / (rrf_k + rank)
            cur.lexical_rank = cur.lexical_rank or h.lexical_rank
            cur.dense_rank = cur.dense_rank or h.dense_rank
            cur.cosine = cur.cosine if cur.cosine is not None else h.cosine
    return sorted(by.values(), key=lambda h: (-h.score, h.chunk_id))[:k]


def _shape(content: str) -> str:
    return re.sub(r"\d[\d,.]*", "#", content.lower())


def dedupe(hits: list[Hit]) -> list[Hit]:
    """Keep only the best-ranked chunk of each group of chunks that read the same apart from their numbers.

    Contracts and carrier agreements share boilerplate clauses; without this, copies of one clause from many
    documents fill the result list and push out the passage the question needs. The kept copy is the best
    ranked one, which is the right document when the question names it (the title is weighted in search).
    """
    seen, out = set(), []
    for h in hits:
        k = _shape(h.content)
        if k not in seen:
            seen.add(k)
            out.append(h)
    return out


def search(engine: Engine, question: str, role: str, cfg: dict, emb: LsaEmbedder,
           mode: str | None = None, k: int | None = None) -> list[Hit]:
    r = cfg["retrieval"]
    mode, k, n = mode or r["mode"], k or r["k"], r["candidates"]
    if mode == "lexical":
        hits = lexical(engine, question, role, n)
    elif mode == "dense":
        hits = dense(engine, question, role, n, emb)
    else:
        hits = fuse([lexical(engine, question, role, n), dense(engine, question, role, n, emb)], 2 * n, r["rrf_k"])
    return (dedupe(hits) if r.get("dedupe", True) else hits)[:k]


def readable_doc_types(engine: Engine, role: str) -> list[str]:
    with engine.connect() as c:
        return list(c.execute(text("SELECT DISTINCT doc_type FROM rag.documents WHERE :r = ANY(access_roles) ORDER BY 1"),
                              {"r": role}).scalars())
