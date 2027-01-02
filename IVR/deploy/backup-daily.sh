#!/usr/bin/env bash
#
# Daily backup of the database and of the stored sound: recordings, uploads and
# prompts. Run on the server by cron.
#
# Writes a compressed dump, checks that it can be read back, and keeps two
# weeks of them. The sound is copied to files/<date>; a file that has not
# changed since the day before takes no extra space. Needs rsync. Set BACKUP_REMOTE (an scp destination such as
# user@host:/folder) in /etc/ivr-monitor.env to also copy each one off this
# server; a backup that lives only here is lost with the server.
#
# Restore the database:
#           docker exec -i ivr-platform-postgres-1 \
#             sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean' < file
#
# Restore the sound, with the minio service stopped:
#           rsync -a --delete files/<date>/ "$(docker volume inspect \
#             -f '{{.Mountpoint}}' ivr-platform_miniodata)/"
#
# The off-server copy keeps files that were deleted here, so a recording erased
# on request must be erased there as well.
#
set -euo pipefail

CONFIG="${MONITOR_CONFIG:-/etc/ivr-monitor.env}"
[ -f "$CONFIG" ] && . "$CONFIG"

CONTAINER="${BACKUP_CONTAINER:-ivr-platform-postgres-1}"
BACKUP_DIR="${BACKUP_DIR:-/root/ivr-backups}"
KEEP_DAYS="${BACKUP_RETENTION_DAYS:-14}"

umask 077
mkdir -p "$BACKUP_DIR"
file="$BACKUP_DIR/ivr-$(date -u +%Y%m%d-%H%M%S).dump"
partial="$file.partial"

docker exec "$CONTAINER" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$partial"

if [ ! -s "$partial" ] || ! docker exec -i "$CONTAINER" pg_restore --list < "$partial" > /dev/null; then
    echo "$(date -u '+%F %T') BACKUP FAILED: $partial is empty or unreadable" >&2
    exit 1
fi
mv "$partial" "$file"
echo "$(date -u '+%F %T') backup written: $file ($(du -h "$file" | cut -f1))"

# Only after a good backup exists are old ones removed.
find "$BACKUP_DIR" -maxdepth 1 -name 'ivr-*.dump' -mtime "+$KEEP_DAYS" -delete

# --- recordings, uploads and prompts ---
fail() { echo "$(date -u '+%F %T') FILE BACKUP FAILED: $1" >&2; exit 1; }
STORE="${BACKUP_FILES_CONTAINER:-ivr-platform-minio-1}"
FILES="$BACKUP_DIR/files"

command -v rsync > /dev/null || fail "rsync is not installed (apt install rsync)"
source=$(docker inspect -f \
    '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}' "$STORE") \
    || fail "cannot find $STORE"
[ -n "$source" ] && [ -d "$source" ] || fail "cannot find the files of $STORE"

mkdir -p "$FILES"
previous=$(find "$FILES" -mindepth 1 -maxdepth 1 -type d -name '20*' ! -name '*.partial' | sort | tail -1)
today="$FILES/$(date -u +%Y%m%d-%H%M%S)"
rsync -a ${previous:+--link-dest="$previous"} "$source/" "$today.partial/" || {
    # 24: a file was deleted while being copied, which is normal on a live system.
    [ $? -eq 24 ] || fail "copying stopped"
}
# rsync gives the folder the date of the original; its age must be that of the copy.
touch "$today.partial"
mv "$today.partial" "$today"
echo "$(date -u '+%F %T') files copied: $today ($(find "$today" -type f | wc -l) files)"
find "$FILES" -mindepth 1 -maxdepth 1 -type d -name '20*' ! -path "$today" \
    -mtime "+$KEEP_DAYS" -exec rm -rf {} +

if [ -n "${BACKUP_REMOTE:-}" ]; then
    rsync -a -e 'ssh -o BatchMode=yes' "$today/" "$BACKUP_REMOTE/files/" \
        || fail "copy to $BACKUP_REMOTE"
    scp -q -o BatchMode=yes "$file" "$BACKUP_REMOTE/" \
        && echo "copied to $BACKUP_REMOTE" \
        || { echo "$(date -u '+%F %T') copy to $BACKUP_REMOTE FAILED" >&2; exit 1; }
fi
