# Databricks notebook source
"""
42_voting_desk_outcomes.py – the voting desk's decisions and votes for the learning lab

Purpose
    Runs last in the nightly job. The voting desk (voting-desk/) keeps every
    decision and all its votes in its own Delta tables, and only approved
    trades reach the Lakebase register. This step
      1. copies every voting desk decision to history.decision_cycle, trades
         turned down included, with the 5-minute bar it was made on,
      2. copies the 9 agents' final votes to history.agent_vote,
      3. measures the price 1 and 4 hours later in research.decision_outcome.
    It covers the last ten days, so moves that were not known yet are filled
    in on a later night. Safe to re-run. Without a voting desk it does nothing.

Why it does its own scoring
    41_decision_outcome.sql measures from the bar of the desk's timeframe. The
    voting desk decides at any minute, so on hourly bars its starting price
    could be an hour old. Here it is the last 5-minute close before the
    decision. This step must run after 41, because 41 reads the same tables.

How a vote is read
    Votes run from -1 (against the trade) to +1 (for it). Here they become a
    view on GBP/USD: above +0.1 is the trade's direction, below -0.1 is the
    opposite one, and anything between is HOLD. Agents that abstained are left
    out. agents_right follows 41's definition: the most common vote matched
    the 4-hour move, and HOLD is right within 10 pips. A tie is not judged.

Parameters (job widgets)
    desk : schema of the voting desk's tables
"""
# COMMAND ----------
dbutils.widgets.text("desk", "posaidon.voting_desk")
DESK = dbutils.widgets.get("desk").strip()
BARS = "posaidon.silver.fx_bars_5m"
DAYS = 10

spark.conf.set("spark.sql.session.timeZone", "UTC")
if not spark.catalog.tableExists(f"{DESK}.decisions"):
    dbutils.notebook.exit(f"no voting desk in {DESK}: nothing to do")

# COMMAND ----------
# ---- 1. Decisions. The register writes IDs with dashes, the voting desk without ----
spark.sql(f"""
    CREATE OR REPLACE TEMP VIEW desk_decisions AS
    SELECT decision_id,
           regexp_replace(decision_id, '^(.{{8}})(.{{4}})(.{{4}})(.{{4}})(.{{12}})$', '$1-$2-$3-$4-$5') AS cycle_id,
           CASE direction WHEN 'long' THEN 'BUY' ELSE 'SELL' END AS side,
           -- the last 5-minute bar that had closed when the decision was made
           timestamp_seconds(floor(unix_timestamp(decided_at) / 300) * 300 - 300) AS bar_ts,
           to_date(from_utc_timestamp(decided_at, 'America/New_York')) AS trade_date,
           split(strategy, ' ')[0] AS strategy_id,
           coalesce(try_cast(regexp_extract(strategy, ' v([0-9]+)', 1) AS INT), 0) AS strategy_version,
           entry, stop, target, outcome, decided_at
    FROM {DESK}.decisions
    WHERE decided_at >= date_sub(current_date(), {DAYS})
""")
# A trade the paper desk opened is already there, with its real entry and stop: only its bar is set.
spark.sql("""
    MERGE INTO posaidon.history.decision_cycle t
    USING desk_decisions s
    ON t.cycle_id = s.cycle_id
    WHEN MATCHED THEN UPDATE SET bar_ts = s.bar_ts
    WHEN NOT MATCHED THEN INSERT
        (cycle_id, session_date, bar_ts, instrument, strategy_id, strategy_version, candidate_side,
         entry, stop, target, final_decision, decided_at, trade_date)
        VALUES (s.cycle_id, s.trade_date, s.bar_ts, 'GBPUSD', s.strategy_id, s.strategy_version, s.side,
                s.entry, s.stop, s.target, CASE s.outcome WHEN 'TRADE' THEN s.side ELSE 'HOLD' END,
                s.decided_at, s.trade_date)
""")

# COMMAND ----------
# ---- 2. Votes: the final round, after the Challenger has spoken --------------------
spark.sql(f"""
    CREATE OR REPLACE TEMP VIEW desk_votes AS
    SELECT concat(d.cycle_id, ':', v.agent) AS vote_id, d.cycle_id, v.agent AS agent_name, v.model AS model_version,
           CASE WHEN abs(v.vote) <= 0.1 THEN 'HOLD'
                WHEN v.vote > 0 THEN d.side
                WHEN d.side = 'BUY' THEN 'SELL' ELSE 'BUY' END AS vote,
           v.confidence, v.reason, d.trade_date
    FROM {DESK}.votes v JOIN desk_decisions d USING (decision_id)
    WHERE v.round = 2 AND NOT v.abstained
""")
spark.sql("""
    MERGE INTO posaidon.history.agent_vote t
    USING desk_votes s
    ON t.vote_id = s.vote_id
    WHEN MATCHED THEN UPDATE SET vote = s.vote, confidence = s.confidence, reason = s.reason
    WHEN NOT MATCHED THEN INSERT
        (vote_id, cycle_id, agent_name, model_version, vote, confidence, reason, trace_id, trade_date)
        VALUES (s.vote_id, s.cycle_id, s.agent_name, s.model_version, s.vote, s.confidence, s.reason, NULL, s.trade_date)
""")

# COMMAND ----------
# ---- 3. Outcomes. A decision with no price bar (market closed) keeps empty moves ---
spark.sql(f"""
    MERGE INTO posaidon.research.decision_outcome t
    USING (
      WITH bars AS (
        SELECT bar_ts, close, row_number() OVER (ORDER BY bar_ts) AS rn
        FROM {BARS}
        WHERE instrument = 'GBPUSD' AND is_complete AND bar_ts >= date_sub(current_date(), {DAYS} + 7)
      ),
      start AS (          -- the bar itself, or the one just before it if the feed skipped one or two
        SELECT d.cycle_id, max(b.rn) AS rn
        FROM desk_decisions d
        JOIN bars b ON b.bar_ts BETWEEN d.bar_ts - INTERVAL 10 MINUTES AND d.bar_ts
        GROUP BY d.cycle_id
      ),
      moves AS (          -- 12 and 48 bars of 5 minutes: 1 and 4 hours of trading time
        SELECT d.cycle_id, d.side,
               (b1.close - b0.close) * 10000 AS move_1h,
               (b4.close - b0.close) * 10000 AS move_4h
        FROM desk_decisions d
        LEFT JOIN start s USING (cycle_id)
        LEFT JOIN bars b0 ON b0.rn = s.rn
        LEFT JOIN bars b1 ON b1.rn = s.rn + 12
        LEFT JOIN bars b4 ON b4.rn = s.rn + 48
      ),
      counted AS (
        SELECT cycle_id, vote, count(*) AS n FROM desk_votes GROUP BY cycle_id, vote
      ),
      majority AS (       -- the most common vote, or nothing when two share first place
        SELECT cycle_id, max(vote) AS vote
        FROM (SELECT *, rank() OVER (PARTITION BY cycle_id ORDER BY n DESC) AS place FROM counted)
        WHERE place = 1
        GROUP BY cycle_id
        HAVING count(*) = 1
      )
      SELECT m.cycle_id,
             CAST(m.move_1h AS DECIMAL(10,1)) AS move_1h_pips,
             CAST(m.move_4h AS DECIMAL(10,1)) AS move_4h_pips,
             CAST(CASE m.side WHEN 'BUY' THEN m.move_4h ELSE -m.move_4h END AS DECIMAL(10,1)) AS would_have_pnl,
             CASE WHEN v.vote IS NULL OR m.move_4h IS NULL THEN NULL
                  WHEN v.vote = 'BUY'  THEN m.move_4h > 0
                  WHEN v.vote = 'SELL' THEN m.move_4h < 0
                  ELSE abs(m.move_4h) <= 10 END AS agents_right
      FROM moves m LEFT JOIN majority v USING (cycle_id)
    ) s
    ON t.cycle_id = s.cycle_id
    WHEN MATCHED THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *
""")

# COMMAND ----------
found = spark.sql("""
    SELECT count(*) AS decisions, count(o.move_1h_pips) AS with_1h, count(o.move_4h_pips) AS with_4h
    FROM desk_decisions d LEFT JOIN posaidon.research.decision_outcome o USING (cycle_id)""").first()
votes = spark.table("desk_votes").count()
print(f"{found.decisions} voting desk decisions and {votes} votes from the last {DAYS} days; "
      f"{found.with_1h} have the 1-hour move, {found.with_4h} the 4-hour move")
