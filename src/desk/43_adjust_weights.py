# Databricks notebook source
"""
43_adjust_weights.py – the Learning lab's daily step for the voting desk

Purpose
    Runs last in the nightly job, after 42_voting_desk_outcomes.py has scored
    the decisions. It counts how often each agent's final vote went the way the
    price moved over the next 4 hours, and moves that agent's voting weight a
    little: up if it was right more than half the time, down if less.
    The next vote uses the new weights. Without a voting desk it does nothing.

The rules are in voting-desk/voting_desk/learn.py
    - A weight moves by at most 0.05 a day and stays between 0.5 and 1.5.
    - Few cases mean small moves: every agent starts with 20 imaginary cases,
      half of them right.
    - Decisions within the same 4 hours count as 1 case, because they share the
      same price move.
    - The Event Calendar agent is not judged: it votes on timing.
    - A weight set by hand outside 0.5 to 1.5 is left alone.
    It never changes a strategy's rules, a threshold or a risk limit.

Where the results go
    agent_weights : one row per change, with the reason. Nothing is overwritten.
    lab_reports   : one summary per day.
    Running it twice on one day gives the same weights as running it once.

Parameters (job widgets)
    desk  : schema of the voting desk's tables
    since : UTC time; earlier decisions are ignored, e.g. your own tests. Trial
            trades asked for by hand are always ignored
    apply : yes, or no to only write the report
"""
# COMMAND ----------
import sys
from datetime import datetime, timezone

sys.path.append("../../voting-desk")
from voting_desk.learn import BY, adjust, report

dbutils.widgets.text("desk", "posaidon.voting_desk")
dbutils.widgets.text("since", "2026-01-01 00:00:00")
dbutils.widgets.dropdown("apply", "yes", ["yes", "no"])
DESK = dbutils.widgets.get("desk").strip()
SINCE = dbutils.widgets.get("since").strip()
APPLY = dbutils.widgets.get("apply") == "yes"

spark.conf.set("spark.sql.session.timeZone", "UTC")
if not spark.catalog.tableExists(f"{DESK}.decisions"):
    dbutils.notebook.exit(f"no voting desk in {DESK}: nothing to do")
spark.sql(f"CREATE TABLE IF NOT EXISTS {DESK}.agent_weights (agent STRING, weight DOUBLE, set_at TIMESTAMP, reason STRING)")
spark.sql(f"CREATE TABLE IF NOT EXISTS {DESK}.lab_reports (report_date DATE, written_at TIMESTAMP, summary STRING)")

# COMMAND ----------
# ---- 1. Every scored vote since the start ------------------------------------------
# Times travel as seconds, so the notebook's own time zone cannot shift them.
decisions = spark.sql(f"""
    SELECT d.decision_id, d.direction, unix_timestamp(d.decided_at) AS at, CAST(o.move_4h_pips AS DOUBLE) AS move_pips
    FROM {DESK}.decisions d
    LEFT JOIN posaidon.research.decision_outcome o ON regexp_replace(o.cycle_id, '-', '') = d.decision_id
    WHERE d.decided_at >= CAST(:since AS TIMESTAMP) AND d.strategy NOT LIKE 'Trial%'""", args={"since": SINCE})
decisions.createOrReplaceTempView("lab_decisions")
votes = [dict(agent=r.agent, vote=r.vote, direction=r.direction, move_pips=r.move_pips,
              decided_at=datetime.fromtimestamp(r.at, timezone.utc))
         for r in spark.sql(f"""SELECT v.agent, v.vote, d.direction, d.at, d.move_pips
                                FROM {DESK}.votes v JOIN lab_decisions d USING (decision_id)
                                WHERE v.round = 2 AND NOT v.abstained AND d.move_pips IS NOT NULL""").collect()]
count = spark.sql("""SELECT count(*) AS n, count(move_pips) AS scored,
                            count_if(at >= unix_timestamp(current_timestamp()) - 86400) AS new
                     FROM lab_decisions""").first()

# COMMAND ----------
# ---- 2. Today's step. A row the lab wrote earlier today is replaced by this run -----
now_in_force = {r.agent: r.weight for r in spark.sql(f"""
    SELECT agent, weight FROM {DESK}.agent_weights
    QUALIFY row_number() OVER (PARTITION BY agent ORDER BY set_at DESC) = 1""").collect()}
before_today = {r.agent: r.weight for r in spark.sql(f"""
    SELECT agent, weight FROM {DESK}.agent_weights
    WHERE NOT (reason LIKE '{BY}%' AND to_date(set_at) = current_date())
    QUALIFY row_number() OVER (PARTITION BY agent ORDER BY set_at DESC) = 1""").collect()}
records = adjust(votes, before_today)
new = [(r.agent, float(r.after), f"{BY}: {r.note}") for r in records
       if round(r.after - now_in_force.get(r.agent, 1.0), 4) != 0]
if APPLY and new:
    spark.createDataFrame(new, "agent STRING, weight DOUBLE, reason STRING").createOrReplaceTempView("lab_weights")
    spark.sql(f"""INSERT INTO {DESK}.agent_weights (agent, weight, set_at, reason)
                  SELECT agent, weight, current_timestamp(), reason FROM lab_weights""")

# COMMAND ----------
# ---- 3. The day's summary -----------------------------------------------------------
strategies = []
if spark.catalog.tableExists(f"{DESK}.paper_trades"):
    strategies = [r.asDict() for r in spark.sql(f"""
        SELECT strategy, count(*) AS closed, count_if(pnl_usd > 0) AS won, coalesce(sum(pnl_usd), 0) AS pnl_usd
        FROM {DESK}.paper_trades WHERE event = 'closed' AND at >= CAST(:since AS TIMESTAMP)
        GROUP BY strategy ORDER BY strategy""", args={"since": SINCE}).collect()]
summary = report(records, count.n, count.scored, count.new, strategies, APPLY)
spark.sql(f"""MERGE INTO {DESK}.lab_reports t USING (SELECT current_date() AS report_date, :s AS summary) s
              ON t.report_date = s.report_date
              WHEN MATCHED THEN UPDATE SET written_at = current_timestamp(), summary = s.summary
              WHEN NOT MATCHED THEN INSERT (report_date, written_at, summary)
                  VALUES (s.report_date, current_timestamp(), s.summary)""", args={"s": summary})
print(summary)
dbutils.notebook.exit(summary)
