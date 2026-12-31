-- Views over the collector's raw table riverboard.otel_metrics_sum.
-- Apply after the collector has started once (it creates the raw table):
--   docker compose exec -T clickhouse clickhouse-client --user riverboard --password "$RB_CLICKHOUSE_PASSWORD" --multiquery < clickhouse/views.sql
-- Safe to apply again: every statement replaces its view.
--
-- A board sends each day's running totals, one data point per stat, with the attribute `day`.
-- It may send the same day more than once (a retry, a later send the same day). The raw table keeps
-- every send; rb_usage keeps the newest value per install, day, stat and attributes, so a resend
-- replaces a count and never adds to it, also after a change of team. A row whose `day` is no date is left out.

CREATE OR REPLACE VIEW riverboard.rb_usage AS
SELECT
    ResourceAttributes['rb.install']                              AS install,
    toDateOrNull(Attributes['day'])                               AS day,
    MetricName                                                    AS stat,
    mapSort(mapFilter((key, value) -> key != 'day', Attributes))  AS attributes,
    argMax(ResourceAttributes['rb.team'], TimeUnix)               AS team,
    argMax(ResourceAttributes['rb.version'], TimeUnix)            AS version,
    argMax(Value, TimeUnix)                                       AS value,
    max(TimeUnix)                                                 AS sent_at
FROM riverboard.otel_metrics_sum
WHERE ServiceName = 'river-board' AND toDateOrNull(Attributes['day']) IS NOT NULL
GROUP BY install, day, stat, attributes;

-- Installs that sent anything on a day, with the team and version of their newest send that day.
CREATE OR REPLACE VIEW riverboard.rb_install_day AS
SELECT day, install, argMax(team, sent_at) AS team, argMax(version, sent_at) AS version
FROM riverboard.rb_usage
GROUP BY day, install;

-- Active installs per team per day.
CREATE OR REPLACE VIEW riverboard.rb_team_day AS
SELECT day, team, uniqExact(install) AS installs
FROM riverboard.rb_install_day
GROUP BY day, team;

-- Each stat per day and set of attributes: the sum over installs, and how many installs sent it.
-- The rb.snap.* stats and rb.use.pages_max are levels: average them, and do not add up days. A board writes no row
-- for a count of zero, so divide a snapshot's total by the installs that sent rb.snap.version that day, and
-- rb.use.pages_max by its own senders. Every board of a team sends the same rb.snap.team_* figures: count the
-- distinct teams with a value, never add them up over installs.
CREATE OR REPLACE VIEW riverboard.rb_stat_day AS
SELECT day, stat, attributes, sum(value) AS total, uniqExact(install) AS installs
FROM riverboard.rb_usage
GROUP BY day, stat, attributes;

-- Earlier versions had a view for one feature stat that no board sends.
DROP VIEW IF EXISTS riverboard.rb_feature;
