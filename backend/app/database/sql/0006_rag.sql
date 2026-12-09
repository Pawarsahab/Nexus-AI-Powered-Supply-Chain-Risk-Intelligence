-- Phase 10: document library for retrieval-augmented answers (Module G, FR-G-4, FR-G-7).
-- Every document is SYNTHETIC (generated from synthetic tables and project configs). Access is enforced at
-- retrieval time from access_roles; chunk text is treated as data, never as instructions.

CREATE SCHEMA IF NOT EXISTS rag;

CREATE TABLE rag.documents (
    doc_id          TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    doc_type        TEXT NOT NULL CHECK (doc_type IN ('supplier_contract', 'carrier_agreement', 'policy')),
    supplier_id     INTEGER REFERENCES core.suppliers(supplier_id),
    carrier_id      INTEGER REFERENCES core.carriers(carrier_id),
    access_roles    TEXT[] NOT NULL CHECK (cardinality(access_roles) > 0),
    source_path     TEXT NOT NULL,
    sha256          TEXT NOT NULL,
    facts           JSONB NOT NULL DEFAULT '{}'::jsonb,
    method_version  TEXT NOT NULL,
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic'),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE rag.chunks (
    chunk_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    doc_id          TEXT NOT NULL REFERENCES rag.documents(doc_id) ON DELETE CASCADE,
    ordinal         INTEGER NOT NULL,
    doc_title       TEXT NOT NULL,
    section         TEXT NOT NULL,
    content         TEXT NOT NULL,
    n_words         INTEGER NOT NULL,
    -- the title carries the supplier or carrier code, which generic clauses do not repeat: weight it highest
    tsv             TSVECTOR GENERATED ALWAYS AS (setweight(to_tsvector('english', doc_title), 'A')
                                                  || setweight(to_tsvector('english', section), 'B')
                                                  || to_tsvector('english', content)) STORED,
    embedding       VECTOR(256),
    embedder        TEXT,
    UNIQUE (doc_id, ordinal)
);
CREATE INDEX ix_chunks_tsv ON rag.chunks USING gin (tsv);
CREATE INDEX ix_chunks_embedding ON rag.chunks USING hnsw (embedding vector_cosine_ops);

-- One row per question answered, for evaluation and audit (no answer text is used for training).
CREATE TABLE rag.queries (
    query_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asked_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_role       TEXT NOT NULL,
    question        TEXT NOT NULL,
    mode            TEXT NOT NULL,
    chunk_ids       BIGINT[] NOT NULL,
    model           TEXT,
    status          TEXT NOT NULL CHECK (status IN ('answered', 'no_evidence', 'refused_access', 'citation_check_failed',
                                                    'llm_unavailable', 'extractive')),
    answer          TEXT,
    citations       JSONB NOT NULL DEFAULT '[]'::jsonb,
    flags           JSONB NOT NULL DEFAULT '[]'::jsonb,
    latency_ms      INTEGER
);
