#!/bin/sh
# Back up the Family Hub database of the deployment in the parent folder.
#
#   sh deploy/backup.sh                 # writes backups/familyhub-YYYYmmdd-HHMMSS.dump
#   sh deploy/backup.sh /path/dir       # another target folder
#
# The dump (pg_dump custom format) is checked by listing its table of contents.
# Copy backups to another machine: a backup on the same disk does not protect against disk loss.
set -eu
cd "$(dirname "$0")/.."
DIR=${1:-backups}
mkdir -p "$DIR"
chmod 700 "$DIR"
FILE="$DIR/familyhub-$(date +%Y%m%d-%H%M%S).dump"

if ! docker compose ps --status running --services 2>/dev/null | grep -qx db; then
  echo "error: the db service is not running (docker compose up -d db)" >&2
  exit 1
fi
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$FILE"
chmod 600 "$FILE"
# a valid custom-format dump has a readable table of contents
if ! docker compose exec -T db pg_restore --list < "$FILE" > /dev/null 2>&1; then
  echo "error: backup $FILE is not readable" >&2
  exit 1
fi
SIZE=$(wc -c < "$FILE" | tr -d ' ')
echo "backup ok: $FILE ($SIZE bytes)"
