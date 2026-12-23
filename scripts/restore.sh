#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: ./scripts/restore.sh <path-to-backup.sql.gz>"
  exit 1
fi

BACKUP_FILE="$1"
DB_URL="${DATABASE_URL:?Set DATABASE_URL before running restore}"

echo "Restoring $BACKUP_FILE into target database..."
gunzip -c "$BACKUP_FILE" | psql "$DB_URL"
echo "Restore complete. Verify ledger with: flask reconcile-ledger"
