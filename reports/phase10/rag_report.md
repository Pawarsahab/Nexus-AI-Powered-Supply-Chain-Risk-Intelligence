# Phase 10: enterprise knowledge and RAG

Every document in the library is SYNTHETIC: generated from the synthetic supply-side tables and the project's configs (`backend/app/rag/corpus.py`). Contract terms that the tables do not hold (penalties, notice periods, payment terms) are seeded draws from the ranges in `configs/rag.yaml`.

Method version rag-1.0. Embeddings: lsa-256 (local, no API). Generation: groq `openai/gpt-oss-20b`.

## 1. Library

| doc_type | documents | chunks | mean_words |
| --- | --- | --- | --- |
| carrier_agreement | 7 | 35 | 45.000 |
| policy | 6 | 29 | 28.000 |
| supplier_contract | 37 | 387 | 50.000 |

50 documents, 451 chunks (largest 174 words). Access: supplier contracts are readable by procurement_manager, executive, admin; carrier agreements by logistics_manager, procurement_manager, executive, admin; policies by every role.

## 2. Retrieval evaluation

160 questions: 134 generated from the documents' stored facts and 26 hand-written (8 of them out of scope, used only in section 3). A hash of the question text puts each one in a 'dev' or a 'test' half. The retrieval mode was chosen on 'dev' by mean reciprocal rank: **lexical**. Figures below are the 'test' half unless stated.

| mode | hit@1 | hit@3 | hit@6 | mrr | top1_doc_ok | n |
| --- | --- | --- | --- | --- | --- | --- |
| dense | 0.712 | 0.950 | 0.988 | 0.834 | 0.825 | 80 |
| hybrid | 0.838 | 0.988 | 1.000 | 0.914 | 0.900 | 80 |
| lexical | 0.938 | 1.000 | 1.000 | 0.967 | 0.938 | 80 |

![retrieval](figures/01_retrieval_by_mode.png)

By question type (test half, chosen mode):

| qtype | hit@1 | hit@3 | hit@6 | mrr | top1_doc_ok | n |
| --- | --- | --- | --- | --- | --- | --- |
| carrier_claims | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 3 |
| carrier_on_time | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 3 |
| contract_line_capacity | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 7 |
| contract_line_lead_time | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 8 |
| contract_line_moq | 0.800 | 1.000 | 1.000 | 0.900 | 0.800 | 10 |
| contract_line_price | 0.857 | 1.000 | 1.000 | 0.929 | 0.857 | 7 |
| contract_term_capacity_notice | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 6 |
| contract_term_late_penalty | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 3 |
| contract_term_payment | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 7 |
| contract_term_returns | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 7 |
| contract_term_termination | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 5 |
| policy | 0.778 | 1.000 | 1.000 | 0.870 | 0.778 | 9 |
| product_only | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 5 |

Hand-written questions only (test half):

| mode | hit@1 | hit@3 | hit@6 | mrr | top1_doc_ok | n |
| --- | --- | --- | --- | --- | --- | --- |
| dense | 0.667 | 0.889 | 0.889 | 0.778 | 0.889 | 9 |
| hybrid | 0.778 | 0.889 | 1.000 | 0.861 | 0.889 | 9 |
| lexical | 0.778 | 1.000 | 1.000 | 0.870 | 0.778 | 9 |

Generated questions share the documents' wording, so they overstate how well retrieval handles real phrasing; the hand-written set is small. Both are reported, never pooled into one headline.

## 3. Answer evaluation

48 questions asked through the full pipeline (role admin, model `openai/gpt-oss-20b`), paced to stay under the rate limit. An answer is correct when it contains the expected value; an out-of-scope question is correct when the assistant declines.

| kind | n | correct | median_latency_ms |
| --- | --- | --- | --- |
| contract/carrier (generated) | 35 | 0.914 | 703.000 |
| out of scope | 8 | 1.000 | 475.500 |
| policy (hand-written) | 5 | 1.000 | 636.000 |

Status of every answer:

| status | n |
| --- | --- |
| answered | 33 |
| extractive | 7 |
| no_evidence | 8 |

Incorrect or rejected answers:

| qtype | question | expected | status | flags |
| --- | --- | --- | --- | --- |
| contract_line_lead_time | What lead time has supplier S-134 contracted for Web Camera? | 12 | extractive | generated answer rejected: no citations |
| product_only | Which suppliers have contracts for Lawn mower? |  | extractive | generated answer rejected: a paragraph with a number has no citation |
| product_only | Which suppliers have contracts for Nike Men's Comfort 2 Slide? |  | extractive | generated answer rejected: no citations |

## 4. Changes after the first evaluation run

The first full run (kept in `rag_results_v1.json`) missed passages in three systematic ways: copies of the same boilerplate clause from many contracts filled the result list; very common words such as "supplier" or "order" counted as much as the one word that identified the answer (Postgres' `ts_rank_cd` has no inverse document frequency); and a clause chunk did not say which supplier or carrier it belonged to. Four changes followed: (1) lexical ranking is now BM25 over the Postgres-stemmed lexemes, with title and section words counted 3x and 2x; (2) near-duplicate chunks (same text apart from numbers) are collapsed to the best-ranked one; (3) document titles name the supplier or carrier; (4) the SYNTHETIC banner is kept in the files but left out of the chunks. The retrieval mode was chosen again on the dev half only. Because the failures were seen on the whole question set, including the test half, the final test figures are optimistic; both runs are shown.

| run | hit@1 | hit@3 | hit@6 | mrr | policy answers correct |
| --- | --- | --- | --- | --- | --- |
| first (hybrid) | 0.612 | 0.912 | 0.950 | 0.757 | 0.600 |
| final (lexical) | 0.938 | 1.000 | 1.000 | 0.967 | 1.000 |

## 5. Safeguards

- **Access control** is applied in the SQL of every retriever, so a role never receives text it may not read. Checked: an analyst asking 108 contract questions received 0 contract chunks.
- **Prompt injection.** Retrieved text is passed as quoted data under a system rule to ignore instructions inside sources; chunks that look like instructions to the assistant are dropped and reported (0 in the current library).
- **Citation and number check.** A generated answer is rejected if it cites no source, cites a source that was not given, contains a number that is not in its cited sources, or has a paragraph with a number and no citation. A rejected answer is replaced by quoted passages (status `extractive`).
- **Bounded retries** (FR-G-5): at most 2 retries per model on rate limits or server errors, then the fallback model, then the extractive answer.
