# API guide

REST with JSON under `/api/v1`. All 71 endpoints with their roles: [endpoints.md](endpoints.md). Machine-readable:
[openapi.json](openapi.json). With `NEXUS_ENV=development` the running API also has interactive pages at
http://127.0.0.1:8001/docs.

Both files are generated from the code: `.venv\Scripts\python.exe scripts\export_openapi.py`. A test fails when they are old.

## Log in

```python
import httpx

api = httpx.Client(base_url="http://127.0.0.1:8001/api/v1")
r = api.post("/auth/login", data={"username": "you@example.com", "password": "..."})   # a form, not JSON
tokens = r.raise_for_status().json()
api.headers["Authorization"] = f"Bearer {tokens['access_token']}"
```

The access token lasts 15 minutes. `POST /auth/refresh` with `{"refresh_token": "..."}` gives a new pair. A refresh token works
once; using it twice ends the whole login, because it may have been stolen.

## Read a list

```python
r = api.get("/shipments", params={"risk_category": "critical", "page_size": 5}).json()
r["data"]    # the rows
r["meta"]    # total, page, sort, filters applied and ignored, data origin, as-of date
```

| Parameter | Meaning |
| --- | --- |
| `page`, `page_size` | From 1; at most 200 rows |
| `sort` | A column, with `-` in front for descending |
| `q` | Search |
| `format=csv` | The whole list as a file |

`meta` says whether the rows are real, synthetic or derived, and which filters an endpoint does not use.

## Ask the analyst

```python
r = api.post("/agents/ask", json={"question": "Which suppliers are critical risk?"}, timeout=120).json()
r["data"]["answer"], r["data"]["status"]    # status "answered_template" means: tables only, no language model
```

`POST /agents/ask/stream` sends one JSON object per line while it works. The evidence for each figure is in the answer and stays
available under `/agents/traces/{trace_id}`.

## Errors

```json
{"error": {"code": "forbidden", "message": "...", "details": []}, "request_id": "9d649b20..."}
```

| Status | Meaning |
| --- | --- |
| 401 | No valid token: log in or refresh |
| 403 | Your role may not do this |
| 404, 409, 422 | Not found, already decided, a value is wrong (`details` says which) |
| 429 | Too many requests; `Retry-After` says how many seconds to wait |
| 503, 504 | Database not reachable, query took too long |

`request_id` is also in the `X-Request-ID` header and in the server's log.
