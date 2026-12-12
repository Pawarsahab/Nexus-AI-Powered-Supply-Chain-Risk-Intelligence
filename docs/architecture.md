# Architecture

NEXUS is one FastAPI application with separate packages, one PostgreSQL database, one website and one container for scheduled
jobs. The reasons are in [decisions](decisions); the diagrams below render on GitHub.

## System

```mermaid
flowchart LR
  user([Browser]) -->|HTTPS| proxy[Caddy<br/>only on a server]
  proxy --> web[Next.js website<br/>keeps the login in httpOnly cookies]
  web -->|REST, access token| api[FastAPI<br/>login, roles, limits, audit]
  subgraph engines [Calculations]
    kpi[KPIs and supplier score]
    ml[Delay model and forecasts]
    graphs[Network graph]
    opt[Optimizer and scenarios]
    alerts[Alert rules]
  end
  api --> engines
  api --> agents[AI analyst<br/>LangGraph]
  agents -->|fixed read-only tools| engines
  agents -.->|question and evidence| groq[(Groq<br/>optional)]
  engines --> db[(PostgreSQL 16<br/>pgvector)]
  worker[Scheduled jobs] --> engines
  setup[Setup] --> db
```

The language model never writes SQL and never produces a number. It chooses tools and writes sentences; every figure in its
answer is compared with the tool results before anyone sees it.

## Data

```mermaid
flowchart LR
  dataco[DataCo file<br/>real, CC BY 4.0] --> raw[raw] --> staging[staging<br/>typed, cleaned]
  staging --> core[core<br/>orders, shipments, customers]
  gen[Generators<br/>fixed seed] --> core2[core<br/>suppliers, stock, carriers<br/>marked synthetic]
  core --> checks{42 quality checks}
  core2 --> checks
  checks -->|pass| analytics[analytics<br/>KPIs, scores, plans]
  checks -->|pass| models[ml<br/>predictions, forecasts, monitoring]
  core2 --> docs[rag<br/>documents, vectors]
  analytics --> app[app<br/>alerts, approvals, users, audit log]
  models --> app
```

Every row in a mixed table has `data_origin` (real, synthetic or derived). The generators' hidden truth is in its own schema
that neither the API nor the analyst can read. Column by column: [database_schema.md](database_schema.md) and
[data_lineage.md](data_lineage.md).

## A question to the AI analyst

```mermaid
sequenceDiagram
  actor U as User
  participant A as API
  participant P as Planner
  participant T as Tools (read-only login)
  participant W as Writer
  participant C as Checker
  U->>A: question
  A->>P: question, role, token budget
  P->>T: at most 12 calls to fixed tools
  T-->>P: tables with numbers [T1], [T2]
  P->>W: evidence only
  W->>C: draft answer
  alt every figure and citation matches
    C-->>U: answer with evidence
  else a figure does not match
    C->>W: rewrite once
    W-->>U: rewritten answer, or plain tables if it still fails
  end
```

Without a Groq key, or when Groq fails or the budget runs out, rules choose the tools and the answer comes from the tables.

## From alert to decision

```mermaid
stateDiagram-v2
  [*] --> Open: a rule finds a problem
  Open --> Acknowledged: someone takes it
  Acknowledged --> Open: it gets worse
  Open --> Pending: sent for approval
  Acknowledged --> Pending: sent for approval
  Pending --> Approved: allowed role, never the requester
  Pending --> Rejected
  Open --> Resolved: fixed, or gone for two runs
  Acknowledged --> Resolved
  Approved --> [*]
  Rejected --> [*]
  Resolved --> [*]
```

An approval is recorded in the audit log. NEXUS never places an order by itself.

## Deployment

```mermaid
flowchart TB
  internet([Internet]) -->|80, 443| proxy
  subgraph host [One computer or server, Docker Compose]
    proxy[proxy<br/>Caddy, certificate]
    web[web :3001]
    api[api :8001<br/>database login nexus_api]
    worker[worker<br/>score, alerts, monitoring]
    backup[backup<br/>daily, kept 7 days]
    setup[setup<br/>migrations, missing steps<br/>runs first, then stops]
    db[(db<br/>PostgreSQL 16)]
    files[/artifacts: model files/]
    proxy --> web --> api --> db
    worker --> db
    setup --> db
    backup --> db
    api -.reads.-> files
    worker -.-> files
    backup -.-> files
  end
```

On a server only the proxy has open ports; on your own computer there is no proxy and the ports answer only to that computer.

## Security in short

| Layer | Protection |
| --- | --- |
| Browser | Tokens only in httpOnly cookies; scripts need a nonce that is new for each page view |
| API | Every route names its roles, and the app refuses to start if one does not; limits per person and address |
| Database | The API's login cannot change orders, models or the audit log; the analyst's role can only read business tables |
| Containers | No root, no extra privileges; the API's file system is read-only |
| Decisions | Nobody approves their own request; each decision is logged |
