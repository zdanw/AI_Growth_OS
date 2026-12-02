#!/usr/bin/env bash
# Nightly logical backup for the Website Intelligence Postgres database.
#
# Usage:
#   DATABASE_URL=postgresql://postgres:postgres@localhost:5432/website_intelligence \
#   BACKUP_DIR=/var/backups/website-intelligence \
#   BACKUP_RETENTION_DAYS=30 \
#   ./scripts/backup.sh
#
# The 30-day dump retention matches docs/ops/backup-retention.md. Application
# row retention (90/180 days) is handled by the worker cron, not this script.
set -euo pipefail

DATABASE_URL="${DATABASE_URL:-postgresql://postgres:postgres@localhost:5432/website_intelligence}"
# Accept SQLAlchemy DSNs (postgresql+psycopg://) — pg_dump wants plain postgresql://.
PG_URL="$(printf '%s' "$DATABASE_URL" | sed -E 's#^(postgresql)\+(psycopg2?|asyncpg)#\1#')"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
BACKUP_RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"

mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$BACKUP_DIR/website_intelligence_${stamp}.dump"

echo "Backing up to $target"
pg_dump --format=custom --no-owner --no-privileges --file="$target" "$PG_URL"

echo "Removing dumps older than ${BACKUP_RETENTION_DAYS} days"
find "$BACKUP_DIR" -name 'website_intelligence_*.dump' -type f \
  -mtime "+${BACKUP_RETENTION_DAYS}" -delete

echo "Done: $(du -h "$target" | cut -f1)"
