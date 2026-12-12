# Deployment guide

## On one computer

You need Docker Desktop (or Docker Engine with Compose 2.24 or newer), Python 3 to create the settings file, and about 6 GB of
disk. The README has the five commands. What they do:

| Step | What happens |
| --- | --- |
| `python scripts/init_env.py` | Makes `.env` with three random secrets. Run it again after an update: it only adds what is new. |
| `docker compose up -d --build` | Builds two images and starts six services in order. |
| `create_user.py` | Creates the first administrator. You type the password; it is not shown or logged. |

| Service | Job | Address |
| --- | --- | --- |
| `db` | PostgreSQL 16 with pgvector | 127.0.0.1:5433 |
| `setup` | Migrations, the API's database login, and each data or model step that is missing. Stops when done. | |
| `api` | FastAPI | 127.0.0.1:8001 |
| `web` | Website | 127.0.0.1:3001 |
| `worker` | Scheduled jobs from `configs/schedule.yaml` | |
| `backup` | One backup a day in `backups/` | |

The addresses answer only on this computer.

**If you already use NEXUS from the source code:** your database, models and account are kept. Run `python scripts/init_env.py`
once, because the API in Docker needs one new password. Stop an API or website you started by hand first, because they use the
same ports.

## Settings

`.env.example` explains every setting. The ones that matter most:

| Setting | Note |
| --- | --- |
| `POSTGRES_PASSWORD` | Owner of the database. The database keeps the password it was created with; changing it here alone locks you out. |
| `NEXUS_DB_APP_PASSWORD` | The API's login. Change it here and run `docker compose up -d`; setup passes it to the database. |
| `NEXUS_JWT_SECRET` | Changing it signs everyone out. |
| `GROQ_API_KEY` | Optional. Without it the analyst answers from tables and quoted passages. |
| `NEXUS_WEB_PORT`, `NEXUS_API_PORT`, `POSTGRES_PORT` | Change one when another program uses the port. |

## On a server with HTTPS

You need a Linux server (2 CPU cores, 4 GB of memory, 20 GB of disk), a domain name that points at it, and ports 80 and 443 open.
Running, the containers use about 1 GB of memory; the first setup needs more.

```bash
git clone <repository> nexus && cd nexus
python3 scripts/init_env.py
nano .env                                            # set NEXUS_DOMAIN=nexus.example.com
mkdir -p artifacts backups reports/ml
sudo chown -R 10001:10001 data artifacts reports/ml  # the containers run as this user, not as root
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm api \
  python scripts/create_user.py --email you@example.com --role admin
```

The second file adds Caddy, which gets and renews the certificate, closes every port except 80 and 443, marks cookies as
secure, hides the API documentation and refuses to start without a signing key.

Before other people use it:

- Keep the server updated, and allow SSH by key only.
- Copy `backups/` to another machine. A backup on the same disk does not survive the disk.
- Create one account per person with the smallest role that fits.
- Remember that the data ends in January 2018: this is a demonstration system until a live source is connected.

## In the cloud

NEXUS has not been deployed to a cloud yet; the files above were tested on one computer, including HTTPS with a local
certificate. They need nothing from a particular provider, only a Linux virtual machine.

| Option | Fits? |
| --- | --- |
| **Virtual machine** (Oracle Always Free, or any paid 4 GB machine) | Yes, recommended. Follow the section above. Oracle's free machines use ARM processors. Building the images for ARM was started but not finished on the development computer, so test that first. Oracle's free allowance was reported as 2 cores and 12 GB in 2026; check the current terms. |
| **Managed containers and database** (for example Cloud Run with Cloud SQL) | Possible, with changes: model files must move to object storage, and setup, jobs and backups become separate jobs. The database is the main cost. |
| **Free web hosting** (512 MB) | No. The API alone uses about 360 MB before the first heavy question, and there is no place for the database and the jobs. |

Steps for a virtual machine: create an Ubuntu machine and open ports 80 and 443 in both the provider's firewall and the
machine's own; install Docker from docs.docker.com; point a domain name at the address; follow "On a server with HTTPS".

## Daily work

```bash
docker compose ps                                                   # state of each service
docker compose logs -f api                                          # one JSON line per request
docker compose run --rm worker python -m backend.app.worker --list  # jobs and their last run
docker compose run --rm worker python -m backend.app.worker --run monitor_models
docker compose stop                                                 # data is kept
```

Never use `docker compose down -v`: `-v` deletes the database.

Retraining is not scheduled. The Models page says when a model needs attention and a person decides (ADR 0013).

### Back up

```bash
docker compose run --rm backup sh /backup.sh now
docker compose run --rm backup sh /backup.sh list
```

A backup holds the database and the model files, because one is useless without the other. `.env` is not in it: keep a copy of
its secrets somewhere safe.

### Restore

```bash
docker compose run --rm backup sh /backup.sh restore nexus_20261212_013000
```

This checks the files and restores into a **new** database, so a mistake cannot destroy the live one. It then prints the two
steps that switch NEXUS to it.

### Update

```bash
docker compose run --rm backup sh /backup.sh now
git pull
python3 scripts/init_env.py
docker compose up -d --build        # setup applies new migrations before the API starts
```

To go back, restore the backup and check out the previous version.

### Migrations

Setup applies them at every start. By hand: `docker compose run --rm setup python -m alembic -c backend/alembic.ini upgrade head`
(`current` shows the version, `downgrade -1` undoes one step and deletes what that step added).

## Troubleshooting

| What you see | Cause | What to do |
| --- | --- | --- |
| `NEXUS_DB_APP_PASSWORD is not set` | `.env` is from an older version | `python scripts/init_env.py`, then start again |
| `the database refused the password` | `POSTGRES_PASSWORD` differs from the one the database was created with | Put the old one back. If it is lost and the data can be rebuilt, remove the volume and set up again |
| `service "setup" didn't complete successfully` | A step failed | `docker compose logs setup` shows which and why. Start again: finished steps are skipped |
| `port is already allocated` | Another program uses 3001, 8001 or 5433 | Change the port in `.env`, or stop the other program |
| `Permission denied` under `/app/data` or `/app/artifacts` | On Linux the folders belong to another user | `sudo chown -R 10001:10001 data artifacts reports/ml` |
| `SHA-256 mismatch` in setup | The dataset was not downloaded completely | Start again |
| `the database uses model files that are not on disk` | Database and `artifacts/` come from different times | Restore both from the same backup |
| Login works, then every page asks to log in | Secure cookies over plain HTTP | Use the HTTPS address, or leave out `docker-compose.prod.yml` |
| `too many login attempts` | 10 tries a minute per address, and an account locks for 15 minutes after 5 wrong passwords | Wait |
| The analyst answers only with tables | No Groq key, or today's free quota is used | Check `GROQ_API_KEY`; the Monitoring page shows the use |
| No certificate | The name does not point at the server, or port 80 is closed | `docker compose -f docker-compose.yml -f docker-compose.prod.yml logs proxy` |
| `sh: not found` or `\r` in the backup log | Scripts cloned with Windows line endings | `git rm --cached -r . -q; git reset --hard` (first save your own changes) |
| No space left on device | Old images | `docker image prune`, `docker builder prune` |
