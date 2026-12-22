#!/bin/sh
# Called by the existing Blackbox cron service with one explicit workspace.
set -eu
ROOT=${1:?Supply the installed catalog workspace}
SCRIPTS="$ROOT/reader-catalog"
export PATH=/usr/local/bin:/usr/bin:/bin
cd "$ROOT"
exec 9>"$ROOT/schedule.lock"
flock -n 9 || exit 0
mkdir -p logs
log="$ROOT/logs/worker-$(date +%F).log"
printf '%s Starting scheduled Classics reader batch\n' "$(date -Iseconds)" >> "$log"
python3 -B "$SCRIPTS/catalog_pass.py" --root "$ROOT" >> "$log" 2>&1
