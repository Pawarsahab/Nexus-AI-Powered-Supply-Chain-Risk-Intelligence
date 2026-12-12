# ADR 0014: deployment (Phase 16)

Status: accepted, 2026-12-12. Requirements: NFR-PORT-1, NFR-MAINT-1, NFR-SEC-3, NFR-SEC-6.

## Context

Until now NEXUS ran from the source code on one computer, in fifteen steps from fifteen phases. It has to start for someone else with
one command, on a budget of zero, without giving up the protections of Phases 13 and 15.

## Decisions

1. **Docker Compose on one machine.** Six services, one file. A second file adds HTTPS for a server.
2. **Setup is a program, not a list of commands.** `scripts/setup_system.py` runs before the API at every start, applies migrations
   and does only the steps whose result is missing. Each step is recorded, so a failed setup continues where it stopped.
3. **Models are trained on the target, not shipped.** The dataset is downloaded with a checked hash and the seed is fixed. A test
   from an empty disk gave the same alerts, supplier scores and risk bands as the development computer.
4. **The API has its own database login** (`nexus_api`, role `nexus_app`, migration 0011). It writes only to the tables its endpoints
   change; it cannot change orders, models or the audit log. Only setup, jobs and backup have the owner's password.
5. **Scheduled jobs run in one container with APScheduler**, as chosen in Phase 1. Each job is a separate process with a time limit,
   a lock against running twice, and a row in `app.job_runs`. Retraining is not scheduled (ADR 0013).
6. **A backup is the database and the model files together.** It runs daily with the same PostgreSQL version as the server. A restore
   always goes into a new database.
7. **The visitor's address is believed only behind our own proxy**, and then only the last one in the list. Otherwise anyone could
   avoid the login limit by sending a header.
8. **Scripts in the website need a nonce** that is new for each page view. The pages are therefore rendered per request, which costs a
   little time; every page needs a login anyway.
9. **The cloud stays a guide.** The project owner chose deployment files without an account for now. The files need only a Linux machine.

## Alternatives considered

- **Kubernetes.** Solves problems of many machines; here it adds only work.
- **Managed services** (Cloud Run, Cloud SQL). Less to maintain, but the database costs money every month and the model files need
  another place.
- **Ready-made images with data and models inside.** Faster first start, but large, and the data could get old without anyone seeing.
- **Celery or cron on the host.** A broker for three jobs a day is too much; host cron would differ per operating system.
- **pgBackRest or streaming replicas.** Right for a company database; a daily dump is enough for a demonstration.

## Consequences

- The first start takes about 10 minutes and needs the internet.
- On Linux, the mounted folders must belong to user 10001.
- One machine means no high availability: an update stops the site for a short time.
