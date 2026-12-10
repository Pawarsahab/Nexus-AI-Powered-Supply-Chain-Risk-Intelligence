# Phase 13 API latency

Generated 2026-12-10 16:10. in-process TestClient, response cache cleared before each call, local Postgres in Docker. Model and graph warm-up at start-up took 8.7 s (done once per process, in the background).

| Target | Endpoint | Calls | p50 (s) | p95 (s) | Target p95 (s) | Meets |
| --- | --- | --- | --- | --- | --- | --- |
| NFR-PERF-1 | KPIs, all | 20 | 0.962 | 1.031 | 1.5 | yes |
| NFR-PERF-1 | KPIs, filtered (Europe, 2017) | 20 | 0.446 | 0.473 | 1.5 | yes |
| NFR-PERF-1 | Shipments page, filtered and sorted | 20 | 0.323 | 0.348 | 1.5 | yes |
| NFR-PERF-1 | Suppliers page | 20 | 0.04 | 0.054 | 1.5 | yes |
| NFR-PERF-1 | Inventory policy page | 20 | 0.04 | 0.047 | 1.5 | yes |
| NFR-PERF-1 | Alerts page | 20 | 0.04 | 0.049 | 1.5 | yes |
| NFR-PERF-1 | Network graph | 20 | 0.044 | 0.054 | 1.5 | yes |
| NFR-PERF-2 | Single shipment live score | 20 | 0.098 | 0.121 | 0.3 | yes |
| NFR-PERF-4 | Agent question, rules only (no LLM) | 5 | 0.123 | 0.158 | 20.0 | yes |

KPI response cache: 0.971 s uncached, 0.0216 s cached.
Agent questions with Groq add one to three LLM calls; they are not timed here to save the free-tier quota.
