#!/bin/bash
# Daily database backup, run by cron.
#
# Everything streams, so no uncompressed dump ever touches the disk; the script
# refuses to start when the disk is nearly full; and old files are pruned, so
# the backups can never fill the disk PostgreSQL lives on.
#
# Settings, all optional: PYTHON (the backend's Python), BACKUP_DIR,
# POSTGRES_NAME (the database), BACKUP_PASSPHRASE_FILE.

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1
PYTHON="${PYTHON:-$DIR/.venv/bin/python}"
DB_NAME="${POSTGRES_NAME:-schoolcore}"

BACKUP_DIR="${BACKUP_DIR:-$DIR/../.backups}"
mkdir -p "$BACKUP_DIR"
TODAY=$(date +%F)

# Backups leave this box, so they should not be readable without a passphrase.
# Put one in this file, readable by root only, and keep a copy off the server:
# a backup is lost with it. To read one back:
#   gpg -d --passphrase-file "$BACKUP_PASSPHRASE_FILE" --batch --pinentry-mode loopback <file>
BACKUP_PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/root/.backup-passphrase}"
if [ -r "$BACKUP_PASSPHRASE_FILE" ]; then
  SEALED=".gpg"
  seal() { gpg --batch --yes --quiet --pinentry-mode loopback --symmetric --cipher-algo AES256 --passphrase-file "$BACKUP_PASSPHRASE_FILE"; }
else
  SEALED=""
  seal() { cat; }
  ./send-discord-alert.sh "⚠️ **Backup is not encrypted** — no passphrase file at $BACKUP_PASSPHRASE_FILE"
fi

# guard: never start a backup that could fill the disk again
FREE_MB=$(df -Pm / | awk 'NR==2 {print $4}')
if [ "$FREE_MB" -lt 700 ]; then
  ./send-discord-alert.sh "🚨 **Backup SKIPPED** — only ${FREE_MB}MB free on /. Free up space, PostgreSQL dies if the disk fills."
  exit 1
fi

# 1) Django JSON dump (same flags/format as before, loaddata-compatible),
#    streamed straight into gzip — uncompressed JSON never touches the disk.
JSON_OUT="$BACKUP_DIR/$TODAY.json.gz$SEALED"
set -o pipefail
"$PYTHON" manage.py dumpdata \
  --exclude auth.permission \
  --exclude contenttypes \
  --natural-foreign \
  --indent 2 \
  | gzip -9 | seal > "$JSON_OUT"
JSON_STATUS=$?
set +o pipefail
if [ "$JSON_STATUS" -ne 0 ]; then
  mv -f "$JSON_OUT" "$JSON_OUT.failed" 2>/dev/null
  ./send-discord-alert.sh "🚨 **Backup FAILED** — dumpdata exited $JSON_STATUS for $TODAY"
fi

# 2) Physical PostgreSQL backup (exact full restore incl. schema/indexes),
#    compressed as it writes. Keeps the last 7 pgdump-* files; prunes ONLY
#    files this job itself created — never touches the .json.gz history.
#    Restore: pg_restore -U postgres -d <database> --clean --if-exists <file>
#    An encrypted one: gpg -d ... <file> | pg_restore -U postgres -d <database> --clean --if-exists
PG_OUT="$BACKUP_DIR/pgdump-$TODAY.dump$SEALED"
set -o pipefail
if (cd /tmp && sudo -u postgres pg_dump -Fc -Z 6 "$DB_NAME") | seal > "$PG_OUT"; then
  set +o pipefail
  ls -1t "$BACKUP_DIR"/pgdump-*.dump* 2>/dev/null | grep -v '\.failed$' | tail -n +8 | xargs -r rm --
else
  set +o pipefail
  mv -f "$PG_OUT" "$PG_OUT.failed" 2>/dev/null
  ./send-discord-alert.sh "🚨 **Backup FAILED** — pg_dump failed for $TODAY"
fi

# 3) Retention for the JSON history: keep the last 14 days plus the 1st of
#    every month as long-term restore points. Without this the directory grows
#    ~84MB every single day and never gives anything back. Only files matching
#    the exact YYYY-MM-DD.json.gz shape this script writes are considered, so a
#    hand-placed file or a *.failed is never touched.
find "$BACKUP_DIR" -maxdepth 1 -type f \
     -regextype posix-extended -regex '.*/[0-9]{4}-[0-9]{2}-[0-9]{2}\.json\.gz(\.gpg)?' \
     -printf '%f\n' 2>/dev/null \
  | sort -r \
  | awk 'NR > 14 && $0 !~ /-01\.json\.gz/' \
  | while read -r stale; do rm -f -- "$BACKUP_DIR/$stale"; done

echo "✅ Backup complete: $JSON_OUT"
ls -lh "$BACKUP_DIR" | tail -5

#
./backup-alert.sh
