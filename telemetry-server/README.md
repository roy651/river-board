# Usage statistics server

Receives the daily usage counts that boards send, stores them in ClickHouse and shows them in Grafana.
It is one compose project, `riverboard-telemetry`, that shares no container, network, volume or port
with other stacks on the same host.

| Service | Image | Host port | Job |
|---|---|---|---|
| collector | otel/opentelemetry-collector-contrib 0.147.0 | 4340 (`RB_INGEST_PORT`) | OTLP/HTTP receiver; refuses a request without the bearer token (401) |
| clickhouse | clickhouse-server 26.9.50.8 | none | raw rows in `riverboard.otel_metrics_sum`, kept 13 months; views on top. At most 3 GB of memory; its own query log kept 7 days, its other log tables off (`clickhouse/config.d/riverboard.xml`) |
| grafana | grafana 12.2.0 | 3340 (`RB_GRAFANA_PORT`) | dashboards; the ClickHouse datasource is provisioned |
| backup | clickhouse-server 26.9.50.8 | none | writes each day's raw rows to `backup/<day>.jsonl.gz`; once an hour it fills in any day of the last 7 that has no file; keeps 30 days |

Data lives in the named volumes `clickhouse-data` and `grafana-data`, and the backups in `./backup`.

The backups lie on the same disk as the data: they help after a mistake in the data, not after the loss of the disk. A copy off this host is not part of this folder.

## Start

```sh
cp .env.example .env          # fill in the token and both passwords, for example with: openssl rand -hex 24
mkdir -p backup
chmod -R a+rX .               # the containers read the mounted files as their own users
chmod 600 .env                # last, so the secrets stay readable by you alone
docker compose up -d
```

After the first start the collector has created the raw table. Then apply the views (safe to repeat):

```sh
set -a; . ./.env; set +a
docker compose exec -T clickhouse clickhouse-client --user riverboard --password "$RB_CLICKHOUSE_PASSWORD" \
    --multiquery < clickhouse/views.sql
```

A server that ran an earlier version of this folder needs its containers made again, so that ClickHouse reads its
config file and the backup runs the new script. It still holds the log tables it no longer writes, and the query log
it had before (ClickHouse kept it as `query_log_0` when the 7-day limit came in). Drop them once:

```sh
chmod a+rX clickhouse clickhouse/config.d clickhouse/config.d/riverboard.xml backup.sh
docker compose up -d --force-recreate clickhouse backup
docker compose exec -T clickhouse sh -c 'clickhouse-client --user riverboard --password "$CLICKHOUSE_PASSWORD" --query "SYSTEM FLUSH LOGS"'
docker compose exec -T clickhouse sh -c 'for t in query_log_0 trace_log text_log metric_log asynchronous_metric_log processors_profile_log part_log \
    query_thread_log query_views_log query_metric_log background_schedule_pool_log asynchronous_insert_log latency_log error_log session_log; do
    clickhouse-client --user riverboard --password "$CLICKHOUSE_PASSWORD" --query "DROP TABLE IF EXISTS system.$t"; done'
```

## What a board sends

One OTLP/HTTP JSON request a day to `http://<host>:4340/v1/metrics` with `Authorization: Bearer <token>`.
Resource attributes: `service.name` = `river-board`, `rb.install`, `rb.team`, `rb.version`.
Each stat is a sum metric (for example `rb.feature.used`) with one data point per day; the attribute `day`
(`YYYY-MM-DD`) says which day it counts, and other attributes (such as `feature`) say what it counts.
Each data point's `timeUnixNano` is the time of sending, not the day it counts: the views pick the newest send by it,
and the backup files rows by it. A board may send the same day again: the views keep the newest value, so a resend
replaces a count. A failed send (any answer but 200) is the board's to retry: the collector keeps nothing in memory.

## Views

| View | Rows |
|---|---|
| `rb_usage` | newest value per install, day, stat and attributes, with the team and version of that send |
| `rb_install_day` | installs that sent anything on a day, with their version |
| `rb_team_day` | active installs per team per day |
| `rb_stat_day` | total and installs per day, stat and attributes |

A new stat needs no change here: it appears in `rb_usage` under its metric name.

## Dashboards

Grafana loads them from `grafana/dashboards/` into the folder "River Board"; they cannot be edited in the UI.
They show counts and averages, never a single install. The default range is the last 30 whole days and today (UTC).

| Dashboard | Shows |
|---|---|
| Overview | active installs, sends and versions per day; installs per team code; every count stat with its total and installs |
| Counts | one chosen count stat: total and installs per day, and totals by attribute value over the range |
| Board shape | one chosen level stat (`rb.snap.*` or `rb.use.pages_max`): average per install and number of installs per day, by attribute value; the team figures (`rb.snap.team_*`): number of teams per day, by attribute value |

The level stats are averaged and never added up: the `rb.snap.*` stats say how a board stands on a day, and
`rb.use.pages_max` is the most pages one install had open on a day.

A board writes no row for a count of zero. The average per install is therefore the total divided by the installs
that took a snapshot that day (those that sent `rb.snap.version`), and a
day with no row for the stat counts as 0 from the day the stat first appears. `rb.use.pages_max` is divided by the installs that sent it.

The `rb.snap.team_*` stats say how a team stands, and every board of a team sends the same figures. They are never
summed or averaged over installs: the dashboard counts the team codes (`rb.team`) with each value.

A new stat needs no dashboard change: it appears in the stat list under its metric name.

A server that already runs takes them up with `chmod -R a+rX grafana clickhouse`, then `docker compose up -d`,
then the views command under Start.

## Restore

```sh
set -a; . ./.env; set +a
zcat backup/<day>.jsonl.gz | docker compose exec -T clickhouse clickhouse-client \
    --user riverboard --password "$RB_CLICKHOUSE_PASSWORD" -d riverboard \
    --query "INSERT INTO otel_metrics_sum FORMAT JSONEachRow"
```

Never run `docker compose down -v`: it deletes the volumes and every stored count.
