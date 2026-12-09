-- Phase 11: agent traces and the approval queue for agent suggestions (Module G, FR-G-2 to FR-G-5, FR-G-8).
-- Agents read through registered tools only; the one thing they may write is a row in app.approval_requests
-- (a request for a person to look at something), never a change to an operational table.

CREATE TABLE app.agent_traces (
    trace_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_role       TEXT NOT NULL,
    question        TEXT NOT NULL,
    task_type       TEXT,
    classified_by   TEXT,                       -- llm | rules
    plan            JSONB NOT NULL DEFAULT '[]'::jsonb,
    steps           JSONB NOT NULL DEFAULT '[]'::jsonb,   -- tool, args, status, attempts, ms, rows, error
    status          TEXT NOT NULL CHECK (status IN ('answered', 'answered_template', 'partial', 'failed', 'refused')),
    answer          TEXT,
    evidence        JSONB NOT NULL DEFAULT '{}'::jsonb,
    llm_calls       INTEGER NOT NULL DEFAULT 0,
    tool_calls      INTEGER NOT NULL DEFAULT 0,
    latency_ms      INTEGER,
    model           TEXT
);
CREATE INDEX ix_agent_traces_created ON app.agent_traces(created_at);

CREATE TABLE app.approval_requests (
    request_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    trace_id        BIGINT REFERENCES app.agent_traces(trace_id) ON DELETE SET NULL,
    requested_by_role TEXT NOT NULL,
    action_type     TEXT NOT NULL CHECK (action_type IN ('review_purchase_proposals', 'review_transfer_proposals',
                                                         'review_supplier', 'review_inventory', 'review_route',
                                                         'other')),
    entity_type     TEXT,
    entity_id       TEXT,
    summary         TEXT NOT NULL,
    evidence        JSONB NOT NULL DEFAULT '{}'::jsonb,
    status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'withdrawn')),
    decided_by      BIGINT REFERENCES app.users(user_id),
    decided_at      TIMESTAMPTZ,
    CONSTRAINT ck_approval_decision CHECK ((status = 'pending') = (decided_by IS NULL))
);
