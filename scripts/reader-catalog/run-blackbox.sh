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
editions=$(python3 -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1],encoding="utf-8-sig"))))' "$SCRIPTS/editions.json")
for edition in $editions; do
  if ! python3 "$SCRIPTS/worker.py" --root "$ROOT" "$edition" --limit 8 >> "$log" 2>&1; then
    printf '%s Batch failed for %s\n' "$(date -Iseconds)" "$edition" >> "$log"
  elif [ -f "$ROOT/editions/$edition/status.json" ]; then
    if ! python3 "$SCRIPTS/export.py" --root "$ROOT" --destination "$ROOT/exports" "$edition" --allow-partial >> "$log" 2>&1; then
      printf '%s No export produced for %s\n' "$(date -Iseconds)" "$edition" >> "$log"
    fi
  fi
done
python3 "$SCRIPTS/stage-continuous.py" --root "$ROOT" >> "$log" 2>&1
