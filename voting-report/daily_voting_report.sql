-- The daily voting report as plain SQL: the same steps and formulas as the Lakeflow Designer flow in README.md.
-- Names assume the repository's default schema, posaidon.voting_desk. It only reads the live tables.
-- created_at is stored in UTC. The report's day is a day in London, so the session must be in UTC.
SET TIME ZONE 'UTC';

-- 1. The table: one row per day, strategy and agent. Every run rebuilds it from all days.
CREATE OR REPLACE TABLE posaidon.voting_desk.daily_voting_report AS
WITH strategy_signals AS (              -- blocks: Proposals with decisions, Report fields, Strategy signals
  SELECT d.decision_id,
         to_date(from_utc_timestamp(p.created_at, 'Europe/London')) AS report_date,
         split(p.strategy, ' ')[0] AS strategy_name
  FROM posaidon.voting_desk.proposals p
  LEFT JOIN posaidon.voting_desk.decisions d ON d.proposal_id = p.proposal_id
  WHERE NOT startswith(p.strategy, 'Trial') AND NOT startswith(p.strategy, 'connection test')
),
final_votes AS (                        -- block: Final votes. Round 2 is the vote after the Challenger has spoken
  SELECT * FROM posaidon.voting_desk.votes WHERE round = 2
)
SELECT s.report_date, s.strategy_name, v.agent,              -- blocks: Signals with votes, By agent
       COUNT(v.agent) AS votes,
       SUM(CASE WHEN v.abstained THEN 1 ELSE 0 END) AS abstained,
       AVG(CASE WHEN NOT v.abstained THEN v.vote END) AS avg_vote,
       AVG(CASE WHEN NOT v.abstained THEN v.confidence END) AS avg_confidence
FROM strategy_signals s
LEFT JOIN final_votes v ON v.decision_id = s.decision_id
GROUP BY s.report_date, s.strategy_name, v.agent;

-- 2. The rows attached to the email as a CSV file: yesterday only.      block: Yesterday by agent
SELECT * FROM posaidon.voting_desk.daily_voting_report
WHERE report_date = date_sub(to_date(from_utc_timestamp(current_timestamp(), 'Europe/London')), 1)
ORDER BY strategy_name, agent;

-- 3. The subject and text of the email: one line per strategy.          blocks: By strategy, Yesterday by strategy, Email text
WITH yesterday_by_strategy AS (
  SELECT split(p.strategy, ' ')[0] AS strategy_name,
         COUNT(DISTINCT p.proposal_id) AS proposals,
         COUNT(DISTINCT d.decision_id) AS decisions,
         SUM(CASE WHEN d.outcome = 'TRADE' THEN 1 ELSE 0 END) AS approved,
         AVG(d.score) AS avg_score,
         AVG(d.agreement) AS avg_agreement
  FROM posaidon.voting_desk.proposals p
  LEFT JOIN posaidon.voting_desk.decisions d ON d.proposal_id = p.proposal_id
  WHERE NOT startswith(p.strategy, 'Trial') AND NOT startswith(p.strategy, 'connection test')
    AND to_date(from_utc_timestamp(p.created_at, 'Europe/London'))
        = date_sub(to_date(from_utc_timestamp(current_timestamp(), 'Europe/London')), 1)
  GROUP BY 1
)
SELECT concat('Posaidon voting report for ',
              date_format(date_sub(to_date(from_utc_timestamp(current_timestamp(), 'Europe/London')), 1), 'EEEE d MMMM yyyy')) AS subject,
  coalesce(nullif(concat_ws('<br>', sort_array(collect_list(concat(
      strategy_name, ': ', proposals, ' proposed, ', decisions, ' voted on, ', approved, ' approved, average score ',
      coalesce(cast(round(avg_score, 2) AS STRING), 'none'), ', average agreement ',
      coalesce(concat(cast(round(100 * avg_agreement) AS INT), '%'), 'none'))))), ''),
    'No strategy proposed a trade on this day.') AS body
FROM yesterday_by_strategy;
