#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${BACKUP_DIR:?set BACKUP_DIR}"
mkdir -p "$BACKUP_DIR"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
tmp="$BACKUP_DIR/.pg-$stamp.sql.zst.tmp"
trap 'rm -f "$tmp"' EXIT
# pg_dump/libpq does not understand SQLAlchemy's +asyncpg driver suffix.
DATABASE_URL="${DATABASE_URL/postgresql+asyncpg:/postgresql:}"
pg_dump --no-owner --no-privileges "$DATABASE_URL" | zstd -T0 -o "$tmp"
zstd -t "$tmp"
mv "$tmp" "$BACKUP_DIR/pg-$stamp.sql.zst"
trap - EXIT
(cd "$BACKUP_DIR" && sha256sum "pg-$stamp.sql.zst" > "pg-$stamp.sql.zst.sha256")
