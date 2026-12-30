#!/bin/sh
# Nightly backup of the raw usage rows: one gzipped JSON-lines file per day, kept 30 days.
# Runs in the compose service "backup", which writes to ./backup on the host.
# Once an hour it writes the file of every day of the last 7 (UTC) that has none, so a day missed while it failed
# or stood still is filled in later. A day older than that is not tried again.
#
# Restore one day into the raw table (the views pick it up), from the host folder:
#   zcat backup/<day>.jsonl.gz | docker compose exec -T clickhouse clickhouse-client \
#     --user riverboard --password "$RB_CLICKHOUSE_PASSWORD" -d riverboard \
#     --query "INSERT INTO otel_metrics_sum FORMAT JSONEachRow"

set -o pipefail

export_day() {
    day="$1"
    out="/backup/$day.jsonl.gz"
    clickhouse-client --host clickhouse --user riverboard --password "$RB_CLICKHOUSE_PASSWORD" -d riverboard \
        --query "SELECT * FROM otel_metrics_sum WHERE toDate(TimeUnix) = '$day' FORMAT JSONEachRow" \
        | gzip > "$out.tmp" \
        && mv "$out.tmp" "$out" \
        && echo "$(date -u +%FT%TZ) $out $(zcat "$out" | wc -l) rows" \
        || { rm -f "$out.tmp"; echo "$(date -u +%FT%TZ) $day failed, tried again in an hour"; return 1; }
}

if [ -n "$1" ]; then
    export_day "$1"
    exit
fi

while true; do
    # 10 minutes past midnight at the earliest, so a send stamped just before midnight is in.
    for ago in 1 2 3 4 5 6 7; do
        day=$(date -u -d "@$(( $(date +%s) - ago * 86400 - 600 ))" +%F)
        [ -f "/backup/$day.jsonl.gz" ] || export_day "$day"
    done
    find /backup -name '*.jsonl.gz' -mtime +30 -delete
    sleep 3600
done
