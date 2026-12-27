-- =============================================================================
-- 41_decision_outcome.sql
-- Measures what the market did after each recent decision and stores it in
-- research.decision_outcome. Runs after 40_copy_register.py as a SQL task with
-- the parameter :timeframe (5m, 15m, 1h, 4h or 1d), and covers the last ten
-- days, because the later moves of a late bar are only known afterwards:
-- rows with a missing move are filled in on a later run. Safe to re-run.
--
-- Definitions
--   move_1h_pips / move_4h_pips : close one hour and four hours after the
--                                 decision, minus the close at the decision,
--                                 in pips (positive = price rose). On the 4h
--                                 and daily charts, where an hour is shorter
--                                 than a bar, they are the moves 1 bar and
--                                 4 bars later.
--   would_have_pnl              : the 4h move in the candidate's direction
--   agents_right                : the majority vote matched the 4h move;
--                                 HOLD is right when the move stayed within
--                                 10 pips
-- =============================================================================
MERGE INTO posaidon.research.decision_outcome t
USING (
  WITH settings AS (
    SELECT CASE :timeframe WHEN '5m' THEN 5 WHEN '15m' THEN 15 WHEN '1h' THEN 60
                           WHEN '4h' THEN 240 WHEN '1d' THEN 1440 END AS bar_minutes
  ),
  bars AS (            -- the timeframe's bars, numbered in time order
    SELECT bar_ts, close, row_number() OVER (ORDER BY bar_ts) AS rn
    FROM IDENTIFIER('posaidon.silver.fx_bars_' || :timeframe)
    WHERE instrument = 'GBPUSD' AND is_complete
      AND bar_ts >= date_sub(current_date(), 30)
  ),
  cycles AS (          -- recent decisions with the close of their bar
    SELECT c.cycle_id, c.candidate_side, b.close AS close_0, b.rn
    FROM posaidon.history.decision_cycle c
    JOIN bars b ON b.bar_ts = c.bar_ts
    WHERE c.trade_date >= date_sub(current_date(), 10)
  ),
  moves AS (           -- closes one hour (or 1 bar) and four hours (or 4 bars) later
    SELECT c.*,
           (b1.close - c.close_0) * 10000 AS move_1h,
           (b4.close - c.close_0) * 10000 AS move_4h
    FROM cycles c
    CROSS JOIN settings s
    LEFT JOIN bars b1 ON b1.rn = c.rn + greatest(1, 60 DIV s.bar_minutes)
    LEFT JOIN bars b4 ON b4.rn = c.rn + greatest(4, 240 DIV s.bar_minutes)
  ),
  majority AS (        -- the most common vote on each decision
    SELECT cycle_id, max_by(vote, n) AS majority_vote
    FROM (SELECT cycle_id, vote, count(*) AS n
          FROM posaidon.history.agent_vote
          WHERE trade_date >= date_sub(current_date(), 10)
          GROUP BY cycle_id, vote)
    GROUP BY cycle_id
  )
  SELECT
    m.cycle_id,
    CAST(m.move_1h AS DECIMAL(10,1)) AS move_1h_pips,
    CAST(m.move_4h AS DECIMAL(10,1)) AS move_4h_pips,
    CAST(CASE m.candidate_side WHEN 'BUY'  THEN m.move_4h
                               WHEN 'SELL' THEN -m.move_4h END AS DECIMAL(10,1)) AS would_have_pnl,
    CASE WHEN v.majority_vote IS NULL OR m.move_4h IS NULL THEN NULL
         WHEN v.majority_vote = 'BUY'  THEN m.move_4h > 0
         WHEN v.majority_vote = 'SELL' THEN m.move_4h < 0
         ELSE abs(m.move_4h) <= 10 END AS agents_right
  FROM moves m
  LEFT JOIN majority v USING (cycle_id)
) s
ON t.cycle_id = s.cycle_id
WHEN MATCHED THEN UPDATE SET *
WHEN NOT MATCHED THEN INSERT *;
