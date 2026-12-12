# ADR 0008: Document library, retrieval and cited answers (Phase 10)

Status: proposed, 2026-12-09.

## Context

Module G needs:

- answers to policy and contract questions from synthetic documents, with citations (FR-G-7);
- answers that show their evidence (FR-G-4);
- bounded retries (FR-G-5);
- prompt-injection controls: retrieved documents are data (NFR security).

The Phase 1 design names PostgreSQL with pgvector for chunks (`rag.documents`, `rag.chunks`). The project owner chose Groq's free tier as the LLM provider (2026-12-09), so the budget is zero. Groq's model list shows no embedding models, and the free and developer plans limit tokens per minute.

## Decision

1. **The corpus is generated, not written by hand.**
   - Every document is labelled SYNTHETIC.
   - There are three document types:
     - one supply agreement per supplier, whose Schedule A is `core.supplier_products` (price, MOQ, lead time, capacity, contract_ref);
     - one service agreement per carrier, with lanes, transit times and capacities from `core.transportation_routes`;
     - six policies, whose thresholds are read from the project's configs.
   - So a document can never contradict the data the other modules use. Terms the tables do not hold are seeded draws, listed in `configs/rag.yaml`. Each document stores its facts as JSON, and the evaluation asks about them.
2. **Chunking by section.** The library is chunked by `##` section, with a limit of 180 words. Long tables are split by rows, with the header repeated. The SYNTHETIC banner is kept in the files but not in the chunks.
3. **Retrieval runs locally, with no API.**
   - Lexical search is BM25 over the lexemes Postgres' English stemmer stores in each chunk's `tsvector`. Title and section words count 3x and 2x. BM25 replaced `ts_rank_cd`, which has no inverse document frequency, after the first evaluation run.
   - Dense vectors are local LSA embeddings: TF-IDF over 1-2 grams, truncated SVD to 256 dimensions, stored in `vector(256)` with an HNSW index.
   - Hybrid search combines both with reciprocal rank fusion.
   - Chunks that read the same apart from their numbers are collapsed to the best-ranked one.
   - Document titles name the supplier or carrier, because a clause chunk is otherwise identical across documents.
   - The mode is chosen on the dev half of the evaluation questions. The final choice is lexical (BM25).
4. **Access control in SQL.** Each document has `access_roles`. Every retriever filters on the caller's role inside the query, so text a role may not read never leaves the database.
5. **Generation via Groq, with checks.**
   - Groq is called through its OpenAI-compatible endpoint, using only the standard library. The default model is `openai/gpt-oss-20b`, with `openai/gpt-oss-120b` as fallback. Temperature is 0, and the context is capped at 1,800 words.
   - Sources are sent as quoted, numbered blocks, under a system rule to ignore instructions inside them.
   - Chunks that look like instructions are dropped before the call and reported.
   - An answer is accepted only if:
     - it cites sources that were actually given;
     - every number in it appears in a cited source;
     - every paragraph that contains a number carries a citation.
   - Otherwise, and whenever the LLM is unavailable, the best passages are quoted with their citations instead (status `extractive`).
   - The model can decline with `INSUFFICIENT_EVIDENCE`.
6. **Bounded retries.** There are at most 2 retries per model, and only on HTTP 429 or 5xx, honouring `retry-after`. Then the fallback model is tried, then the extractive answer.
7. **Audit.** Every question is logged in `rag.queries` with the role, the chunk ids, the model, the status, the answer and the flags.

## Consequences

- The system works with no key at all, as retrieval plus quoted passages. The key only adds fluent answers.
- Generated evaluation questions share the documents' wording, so they flatter retrieval. The hand-written set is small (18 policy questions and 8 out-of-scope questions). Both are reported separately.
- LSA is a weak semantic model. Paraphrases with no shared words can be missed. A neural embedder can replace it behind the same interface. A local one would need a model download of about 100 MB.
- The injection filter is a pattern list. It catches common phrasings, not every attack; the system rule and the lack of any write tool are the main defences.
- Phase 11 agents call `rag.answer.ask` as a tool. Phase 13 exposes it through the API.
