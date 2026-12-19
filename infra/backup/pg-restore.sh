#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${BACKUP_FILE:?set BACKUP_FILE to the .sql.zst produced by pg-backup.sh}"
DATABASE_URL="${DATABASE_URL:?set DATABASE_URL}"
DATABASE_URL="${DATABASE_URL/postgresql+asyncpg:/postgresql:}"
[[ -f "$BACKUP_FILE" ]]
zstd -t "$BACKUP_FILE"
if [[ -f "$BACKUP_FILE.sha256" ]]; then
  (cd "$(dirname "$BACKUP_FILE")" && sha256sum --check "$(basename "$BACKUP_FILE").sha256")
else
  echo "warning: no SHA-256 sidecar found for $BACKUP_FILE" >&2
fi
echo "Restore is additive; target database must be empty or explicitly prepared." >&2
zstd -dc "$BACKUP_FILE" | psql "$DATABASE_URL"
