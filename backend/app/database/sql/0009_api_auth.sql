-- Phase 13: API authentication (FR-P-1, NFR-SEC-1).
--
-- app.users gains a display name, login bookkeeping and a lockout window after repeated failed
-- logins. app.refresh_tokens stores only a SHA-256 hash of each refresh token, never the token.
-- Tokens rotate on every refresh; each login starts a family, and presenting a token that was
-- already rotated or revoked revokes the whole family (refresh-token reuse detection).

ALTER TABLE app.users
    ADD COLUMN IF NOT EXISTS full_name            TEXT,
    ADD COLUMN IF NOT EXISTS last_login_at        TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS failed_logins        INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS locked_until         TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS password_changed_at  TIMESTAMPTZ NOT NULL DEFAULT now();

ALTER TABLE app.users DROP CONSTRAINT IF EXISTS ck_users_email;
ALTER TABLE app.users ADD CONSTRAINT ck_users_email CHECK (email = lower(email) AND position('@' IN email) > 1);

CREATE TABLE IF NOT EXISTS app.refresh_tokens (
    token_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES app.users(user_id) ON DELETE CASCADE,
    family_id    UUID NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,
    issued_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    used_at      TIMESTAMPTZ,
    revoked_at   TIMESTAMPTZ,
    revoke_reason TEXT,
    client_ip    TEXT,
    user_agent   TEXT,
    CHECK (expires_at > issued_at)
);
CREATE INDEX IF NOT EXISTS ix_refresh_family ON app.refresh_tokens (family_id);
CREATE INDEX IF NOT EXISTS ix_refresh_user ON app.refresh_tokens (user_id) WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_audit_user ON app.audit_logs (user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_audit_action ON app.audit_logs (action, created_at);
