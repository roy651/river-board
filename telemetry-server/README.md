# Usage statistics server

Receives the daily usage counts that boards send, stores them in ClickHouse and shows them in Grafana.
It is one compose project, `riverboard-telemetry`, that shares no container, network, volume or port
with other stacks on the same host.

| Service | Image | Host port | Job |
|---|---|---|---|
| collector | otel/opentelemetry-collector-contrib 0.147.0 | 4340 (`RB_INGEST_PORT`) | OTLP/HTTP receiver; refuses a request without the bearer token (401) |
| clickhouse | clickhouse-server 26.9.50.8 | none | raw rows in `riverboard.otel_metrics_sum`, kept 13 months; views on top |
| grafana | grafana 12.2.0 | 3340 (`RB_GRAFANA_PORT`) | dashboards; the ClickHouse datasource is provisioned |
| backup | clickhouse-server 26.9.50.8 | none | writes yesterday's raw rows to `backup/<day>.jsonl.gz` once a day, keeps 30 days |

Data lives in the named volumes `clickhouse-data` and `grafana-data`, and the backups in `./backup`.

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
| `rb_feature` | uses and installs per feature per day |

A new stat needs no change here: it appears in `rb_usage` under its metric name.

## Restore

```sh
set -a; . ./.env; set +a
zcat backup/<day>.jsonl.gz | docker compose exec -T clickhouse clickhouse-client \
    --user riverboard --password "$RB_CLICKHOUSE_PASSWORD" -d riverboard \
    --query "INSERT INTO otel_metrics_sum FORMAT JSONEachRow"
```

Never run `docker compose down -v`: it deletes the volumes and every stored count.
