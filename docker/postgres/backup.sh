#!/bin/sh
# Backups of the database and the model files it refers to, in ./backups.
#
#   docker compose run --rm backup sh /backup.sh now              one backup now
#   docker compose run --rm backup sh /backup.sh list
#   docker compose run --rm backup sh /backup.sh restore NAME     into a new database next to the live one; nothing is replaced
#
# The backup service runs `daily`: one backup a day, the first at start-up if today has none.
set -eu
cd /backups
keep=${KEEP_DAYS:-7}

now() {
  name="nexus_$(date -u +%Y%m%d_%H%M%S)"
  trap 'rm -rf "/backups/$name.part"' EXIT
  mkdir "$name.part"
  pg_dump --format=custom --file="$name.part/database.dump"
  pg_restore --list "$name.part/database.dump" > /dev/null          # readable?
  tar -C / -czf "$name.part/artifacts.tar.gz" artifacts
  (cd "$name.part" && sha256sum database.dump artifacts.tar.gz > SHA256SUMS)
  mv "$name.part" "$name"                                           # only complete backups get the final name
  echo "backup $name: $(du -sh "$name" | cut -f1)"
  find . -maxdepth 1 -type d -name 'nexus_*' -mtime "+$keep" ! -name "$name" -exec rm -rf {} +
}

case "${1:-}" in
  now) now ;;
  list) ls -1d nexus_* 2>/dev/null || echo "no backups yet" ;;
  daily)
    while true; do
      ls -d "nexus_$(date -u +%Y%m%d)_"* > /dev/null 2>&1 || (now) || echo "BACKUP FAILED"
      sleep 3600
    done ;;
  restore)
    src=${2:?name of the backup, see list}
    (cd "$src" && sha256sum -c SHA256SUMS)
    new="nexus_restored_$(date -u +%Y%m%d_%H%M%S)"
    for r in nexus_readonly nexus_app; do                           # roles are not part of a database backup
      psql -d postgres -qc "DO \$\$ BEGIN CREATE ROLE $r NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END \$\$"
    done
    createdb "$new"
    pg_restore --exit-on-error --no-owner --dbname="$new" "$src/database.dump"
    psql -d "$new" -c "SELECT (SELECT count(*) FROM core.orders) AS orders, (SELECT count(*) FROM app.users) AS users,
                              (SELECT version_num FROM public.alembic_version) AS migration"
    mkdir -p "$src/artifacts_unpacked"
    tar -C "$src/artifacts_unpacked" -xzf "$src/artifacts.tar.gz"
    echo "Restored into the database $new. To use it: set POSTGRES_DB=$new in .env, copy the model files from"
    echo "backups/$src/artifacts_unpacked/artifacts to ./artifacts, then run: docker compose up -d" ;;
  *) sed -n '2,8p' /backup.sh; exit 2 ;;
esac
