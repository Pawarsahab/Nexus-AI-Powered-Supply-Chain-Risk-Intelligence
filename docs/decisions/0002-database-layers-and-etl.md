# ADR 0002: Database layers, migrations and full-refresh ETL

- Status: proposed (Phase 3), pending the project owner's approval
- Date: 2026-12-07

## Decisions

1. **Eight schemas** in one PostgreSQL 16 database: `raw`, `staging`, `core`, `analytics`, `ml`, `app` (from Phase 1) plus `etl` (run log and data quality results) and `synthetic_truth` (hidden generator parameters). The two additions keep lineage queryable and keep ground truth away from scoring code and from the read-only role.
2. **Schema changes only through Alembic**, with the DDL kept as plain SQL files (`backend/app/database/sql/`) that migrations execute. Plain SQL is easier to review than ORM-generated DDL; ORM models will be added in Phase 13 for the API only where needed.
3. **ETL is SQL for set-based transforms, Python for generation.** raw → staging → core is SQL (fast, transparent); synthetic generation is pandas/NumPy with named, seeded random streams.
4. **Full refresh** instead of incremental loads: the source is a static file, so a full rebuild in about 90 seconds is simpler and guarantees idempotency.
5. **Host port 5433** for PostgreSQL, because 5432 is already used by another local project on this machine. Configurable through `POSTGRES_PORT`.
6. **Synthetic suppliers and warehouses: 37 and 15.** The Phase 2 spec suggested about 35 to 45 suppliers and 10 to 12 warehouses. 15 warehouses (one DC per market plus regional warehouses) are needed so that every one of the 23 destination regions is served from its own market.

## Consequences

- Re-running the ETL deletes predictions, forecasts and risk scores. Later phases recompute them after each load (they are derived).
- No ORM layer yet; tests and later services use SQLAlchemy Core with bound parameters.
