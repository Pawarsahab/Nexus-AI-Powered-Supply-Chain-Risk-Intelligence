-- Runs once, when the database volume is first created.
-- Schemas and tables are created by Alembic migrations, not here.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Read-only role for analytics and the AI agent layer (NFR-SEC-3).
-- It has no login; Phase 13 creates a login user that is granted this role.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_readonly') THEN
        CREATE ROLE nexus_readonly NOLOGIN;
    END IF;
END
$$;
