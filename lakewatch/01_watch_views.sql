-- Posaidon under Lakewatch: 3 views for the 3 detection rules, and 2 tables for fire drills.
-- The views only read the live tables. Test rows go into the drill tables, never into the live ones.
-- In watch.hourly_votes, replace YOUR_JOB_ID with the id of your hourly voting job.
CREATE SCHEMA IF NOT EXISTS posaidon.watch COMMENT 'What Lakewatch reads: views on the live tables, plus fire-drill rows';

CREATE TABLE IF NOT EXISTS posaidon.watch.drill_paper_trades
  (at TIMESTAMP, event STRING, decision_id STRING, direction STRING, strategy STRING, units INT, price DOUBLE);
CREATE TABLE IF NOT EXISTS posaidon.watch.drill_agent_weights
  (agent STRING, weight DOUBLE, set_at TIMESTAMP, reason STRING);

-- 1. Every paper trade that was opened, with the approval behind it, if there is one.
CREATE OR REPLACE VIEW posaidon.watch.opened_trades AS
WITH t AS (
  SELECT at, decision_id, direction, strategy, units, price, false AS is_drill
  FROM posaidon.voting_desk.paper_trades WHERE event = 'opened'
  UNION ALL
  SELECT at, decision_id, direction, strategy, units, price, true
  FROM posaidon.watch.drill_paper_trades WHERE event = 'opened')
SELECT t.*, d.outcome AS decision_outcome, d.direction AS decision_direction, d.decided_at,
       coalesce(d.outcome = 'TRADE' AND d.direction = t.direction
                AND d.decided_at BETWEEN t.at - INTERVAL 1 HOUR AND t.at + INTERVAL 5 MINUTES, false) AS approved
FROM t LEFT JOIN posaidon.voting_desk.decisions d ON d.decision_id = t.decision_id;

-- 2. Every change of a voting weight, next to the weight before it. An agent without a row starts at 1.
CREATE OR REPLACE VIEW posaidon.watch.weight_changes AS
SELECT agent, set_at, coalesce(lag(weight) OVER (PARTITION BY agent ORDER BY set_at), 1.0) AS weight_before,
       weight AS weight_after, reason, false AS is_drill
FROM posaidon.voting_desk.agent_weights
UNION ALL
SELECT x.agent, x.set_at, coalesce(max_by(w.weight, w.set_at), 1.0), x.weight, x.reason, true
FROM posaidon.watch.drill_agent_weights x
LEFT JOIN posaidon.voting_desk.agent_weights w ON w.agent = x.agent AND w.set_at < x.set_at
GROUP BY x.agent, x.set_at, x.weight, x.reason;

-- 3. Every hour in the last 7 days when the vote should have started (20 past, Monday to Friday, UK time).
CREATE OR REPLACE VIEW posaidon.watch.hourly_votes AS
WITH slots AS (
  SELECT hour + INTERVAL 20 MINUTES AS due_at
  FROM (SELECT explode(sequence(date_trunc('HOUR', current_timestamp()) - INTERVAL 7 DAYS,
                                date_trunc('HOUR', current_timestamp()) - INTERVAL 2 HOURS, INTERVAL 1 HOUR)) AS hour)),
runs AS (
  SELECT run_id, min(period_start_time) AS started_at, max_by(result_state, period_end_time) AS result
  FROM system.lakeflow.job_run_timeline
  WHERE job_id = 'YOUR_JOB_ID' AND run_type = 'JOB_RUN' AND period_start_time >= current_timestamp() - INTERVAL 8 DAYS
  GROUP BY run_id)
SELECT s.due_at, CASE WHEN count(r.run_id) = 0 THEN 'NEVER STARTED'
                      WHEN count_if(r.result = 'SUCCEEDED') > 0 THEN 'OK' ELSE 'FAILED' END AS state
FROM slots s LEFT JOIN runs r ON r.started_at >= s.due_at - INTERVAL 2 MINUTES AND r.started_at < s.due_at + INTERVAL 40 MINUTES
WHERE weekday(from_utc_timestamp(s.due_at, 'Europe/London')) < 5
  AND s.due_at >= (SELECT min(started_at) FROM runs)      -- before the job's first run, nothing was due
GROUP BY s.due_at;
