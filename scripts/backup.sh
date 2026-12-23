#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

DB_URL="${DATABASE_URL:?Set DATABASE_URL before running backup}"
OUT_FILE="$BACKUP_DIR/tapcash_${TIMESTAMP}.sql.gz"

echo "Backing up PostgreSQL database to $OUT_FILE ..."
pg_dump "$DB_URL" | gzip > "$OUT_FILE"
echo "Backup complete: $OUT_FILE"
