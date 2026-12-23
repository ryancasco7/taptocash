#!/usr/bin/env bash
set -euo pipefail

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "Running TapCash database migrations..."
  flask db upgrade
  flask bootstrap
fi

exec "$@"
