# Databricks notebook source
"""
02c_agent_memory.py – the voting agents' past cases, for RAG

Purpose
    Turns every scored vote of the voting desk (voting-desk/) into a short
    document in posaidon.bronze.documents_raw: what the agent said, how sure it
    was, and what GBP/USD did in the next 4 hours. 03_prepare.py then puts it in
    the search index, tagged case_<agent>, so each agent finds only its own
    cases. Without a voting desk it does nothing. Safe to re-run.

Rules
    - A case is dated 4 hours after the decision, when its result was known, so
      the as_of filter never shows an agent a result too early.
    - Votes count for or against a trade. Except for the two agents that judge
      the trade itself, they are turned back into a view on GBP/USD, because
      those agents must not be told which way a trade goes.
    - Trial trades asked for by hand are left out, and so is the event calendar.

Parameters (job widgets)
    desk  : schema of the voting desk's tables
    since : UTC time; earlier decisions are ignored, e.g. your own tests
"""
# COMMAND ----------
dbutils.widgets.text("desk", "posaidon.voting_desk")
dbutils.widgets.text("since", "2026-01-01 00:00:00")
DESK = dbutils.widgets.get("desk").strip()
spark.conf.set("spark.sql.session.timeZone", "UTC")
if not spark.catalog.tableExists(f"{DESK}.votes"):
    dbutils.notebook.exit(f"no voting desk in {DESK}: nothing to do")

# COMMAND ----------
added = spark.sql(f"""
    INSERT INTO posaidon.bronze.documents_raw
    WITH cases AS (
      SELECT concat(v.agent, ':', v.decision_id) AS source_id, v.agent, d.decided_at, d.direction, d.strategy,
             v.vote, v.confidence, v.reason, o.move_4h_pips AS move,
             CASE d.direction WHEN 'long' THEN v.vote ELSE 0 - v.vote END AS view
      FROM {DESK}.votes v
      JOIN {DESK}.decisions d USING (decision_id)
      JOIN posaidon.research.decision_outcome o ON regexp_replace(o.cycle_id, '-', '') = d.decision_id
      WHERE v.round = 2 AND NOT v.abstained AND v.agent <> 'event_calendar' AND d.strategy NOT LIKE 'Trial%'
        AND o.move_4h_pips IS NOT NULL AND d.decided_at >= CAST(:since AS TIMESTAMP)
    )
    SELECT current_timestamp(), source_id, 'agent_memory', NULL,
           to_json(named_struct(
             'title', 'Past case',
             'summary', concat(
                'On ', date_format(decided_at, 'yyyy-MM-dd HH:mm'), ' UTC you ',
                CASE WHEN agent = 'market_regime'
                     THEN concat('gave ', format_string('%+.2f', vote), ' to a ', direction, ' trade by ', split(strategy, ' ')[0])
                     ELSE concat('scored GBP/USD ', format_string('%+.2f', view)) END,
                ' with confidence ', format_string('%.2f', confidence), ': ', reason,
                ' In the next 4 hours GBP/USD moved ', format_string('%+.1f', CAST(move AS DOUBLE)), ' pips.'),
             'body', '',
             'published', date_format(decided_at + INTERVAL 4 HOURS, "yyyy-MM-dd'T'HH:mm:ss'Z'")))
    FROM cases c
    WHERE NOT EXISTS (SELECT 1 FROM posaidon.bronze.documents_raw r
                      WHERE r.source = 'agent_memory' AND r.source_id = c.source_id)
""", args={"since": dbutils.widgets.get("since").strip()}).collect()
print(f"new cases: {added[0][0] if added else 0}")
