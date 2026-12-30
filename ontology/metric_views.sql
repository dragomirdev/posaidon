-- Posaidon Ontology: 4 metric views, one definition for each number the desk talks about.
-- They only read existing tables and cost nothing until somebody queries them. Safe to re-run,
-- but run tags.sql again afterwards. Names assume the repository's defaults: catalog posaidon,
-- schemas voting_desk, research and gold.
CREATE SCHEMA IF NOT EXISTS posaidon.ontology COMMENT 'Posaidon Ontology: shared definitions of the trading desk''s numbers. Views only, no data of its own.';

-- The nightly job fills this table. Created here too, so the views work before its first run.
CREATE SCHEMA IF NOT EXISTS posaidon.research;
CREATE TABLE IF NOT EXISTS posaidon.research.decision_outcome (
  cycle_id STRING NOT NULL, move_1h_pips DECIMAL(10,1), move_4h_pips DECIMAL(10,1), would_have_pnl DECIMAL(10,1),
  agents_right BOOLEAN, CONSTRAINT decision_outcome_pk PRIMARY KEY (cycle_id));

-- 1. Paper trades: one row per trade that was opened -----------------------------------------------
CREATE OR REPLACE VIEW posaidon.ontology.paper_trading_metrics
WITH METRICS LANGUAGE YAML AS $$
version: 1.1
comment: "Results of the desk's paper trades on GBP/USD, after costs. One row per opened trade. Simulated money only: no real order was placed."
source: |
  SELECT o.position_id, o.decision_id, o.strategy, o.direction, o.units,
         o.at AS opened_at, c.at AS closed_at, c.reason AS exit_reason, c.pnl_usd,
         CASE o.direction WHEN 'long' THEN c.price - o.price ELSE o.price - c.price END * 10000 AS net_pips
  FROM posaidon.voting_desk.paper_trades o
  LEFT JOIN posaidon.voting_desk.paper_trades c ON c.position_id = o.position_id AND c.event = 'closed'
  WHERE o.event = 'opened'
fields:
  - name: strategy
    expr: strategy
    display_name: Strategy
    comment: "Strategy that proposed the trade, for example ema_5_8_13."
  - name: direction
    expr: direction
    display_name: Direction
    comment: "long = buy GBP/USD, short = sell GBP/USD."
    synonyms: ['side', 'buy or sell']
  - name: trade_status
    expr: CASE WHEN closed_at IS NULL THEN 'open' ELSE 'closed' END
    display_name: Trade status
  - name: exit_reason
    expr: exit_reason
    display_name: Exit reason
    comment: "Why the trade was closed: for example stop, target, time, event or risk_halt."
  - name: opened_date
    expr: to_date(opened_at)
    display_name: Opened on (UTC)
  - name: closed_date
    expr: to_date(closed_at)
    display_name: Closed on (UTC)
  - name: closed_month
    expr: date_trunc('MONTH', closed_at)
    display_name: Month closed (UTC)
measures:
  - name: trades_opened
    expr: COUNT(*)
    display_name: Trades opened
  - name: trades_closed
    expr: COUNT(closed_at)
    display_name: Trades closed
  - name: win_rate
    expr: COUNT_IF(pnl_usd > 0) / NULLIF(COUNT(closed_at), 0)
    display_name: Win rate
    comment: "Share of closed trades that made money after costs. Open trades are left out. Empty when nothing has closed. With fewer than 20 closed trades it says very little."
    synonyms: ['percent won', 'hit rate', 'winning trades']
    format:
      type: percentage
      decimal_places:
        type: exact
        places: 1
  - name: net_pips
    expr: SUM(net_pips)
    display_name: Pips after costs
    comment: "Pips gained or lost by closed trades, after 1 pip of cost on the way in and 1 on the way out."
    synonyms: ['net pips', 'pips after costs', 'total pips']
  - name: avg_net_pips
    expr: AVG(net_pips)
    display_name: Average pips per trade after costs
  - name: net_pnl_usd
    expr: SUM(pnl_usd)
    display_name: Paper profit or loss (USD)
    comment: "Simulated profit or loss on the 1,000 USD paper account, after costs."
    synonyms: ['profit', 'P&L', 'pnl']
    format:
      type: currency
      currency_code: USD
      decimal_places:
        type: exact
        places: 2
$$;

-- 2. Agent accuracy: one row per scored final vote, read the way the Learning lab reads it.
-- The rules repeat voting-desk/voting_desk/learn.py: change both together. The start time is the
-- `since` setting of src/desk/43_adjust_weights.py: use the same value in both.
CREATE OR REPLACE VIEW posaidon.ontology.agent_accuracy_metrics
WITH METRICS LANGUAGE YAML AS $$
version: 1.1
comment: "How often each of the 9 voting agents' final votes went the way GBP/USD moved in the next 4 hours. Same counting rules as the Learning lab's nightly weight change. It says whether an agent followed the price, not whether trades made money. Holds scored votes only: no rows means no vote has a score yet, so name no best agent."
source: |
  WITH final_votes AS (
    SELECT v.agent, v.vote, v.confidence, d.direction, d.decided_at, CAST(o.move_4h_pips AS DOUBLE) AS move_4h_pips
    FROM posaidon.voting_desk.votes v
    JOIN posaidon.voting_desk.decisions d ON d.decision_id = v.decision_id
    LEFT JOIN posaidon.research.decision_outcome o ON regexp_replace(o.cycle_id, '-', '') = d.decision_id
    WHERE v.round = 2 AND NOT v.abstained AND d.strategy NOT LIKE 'Trial%'
      AND d.decided_at >= TIMESTAMP '2026-01-01 00:00:00+00:00'
  ),
  judged AS (
    SELECT *, floor(unix_timestamp(decided_at) / 14400) AS case_block,
           CASE WHEN agent = 'event_calendar' OR abs(vote) <= 0.1 OR abs(move_4h_pips) <= 2 OR move_4h_pips IS NULL THEN NULL
                WHEN (vote > 0) = (CASE direction WHEN 'long' THEN move_4h_pips > 0 ELSE move_4h_pips < 0 END) THEN 1D
                ELSE 0D END AS was_right
    FROM final_votes
  )
  SELECT *, 1D / count(*) OVER (PARTITION BY agent, case_block) AS case_share
  FROM judged WHERE was_right IS NOT NULL
fields:
  - name: agent
    expr: CASE agent WHEN 'government_fiscal' THEN 'Government and Fiscal' WHEN 'oil_energy' THEN 'Oil and Energy' ELSE initcap(replace(agent, '_', ' ')) END
    display_name: Voting agent
    comment: "One of the 9 AI voting agents, for example Inflation or Monetary Policy."
    synonyms: ['voter', 'agent name']
  - name: decision_date
    expr: to_date(decided_at)
    display_name: Decision date (UTC)
  - name: decision_month
    expr: date_trunc('MONTH', decided_at)
    display_name: Decision month (UTC)
measures:
  - name: scored_votes
    expr: COUNT(*)
    display_name: Scored votes
    comment: "Final votes that could be marked right or wrong. Abstentions and trial trades asked for by hand are left out."
  - name: scored_cases
    expr: COALESCE(SUM(case_share), 0)
    display_name: Scored cases
    comment: "Votes within the same 4 hours count as 1 case, because they share one price move. Votes near 0 and moves of 2 pips or less are not counted."
    synonyms: ['cases']
  - name: accuracy
    expr: SUM(was_right * case_share) / SUM(case_share)
    display_name: Agent accuracy
    comment: "Share of scored cases in which the price went the way of the vote. Always show it with scored_cases: with fewer than 20 cases it is mostly chance. Event Calendar has no rows, because it votes on timing and is not judged."
    synonyms: ['how often right', 'hit rate of agents', 'most accurate agent']
    format:
      type: percentage
      decimal_places:
        type: exact
        places: 1
$$;

-- Today's voting weights: a plain view, one row per agent
CREATE OR REPLACE VIEW posaidon.ontology.current_voting_weights
COMMENT 'Voting weight of each of the 9 voting agents right now. Every agent starts at 1. The Learning lab moves it by at most 0.05 a day, between 0.5 and 1.5.' AS
SELECT a.agent, coalesce(w.weight, 1.0) AS voting_weight, w.set_at AS last_changed_at, w.reason AS last_change_reason
FROM (SELECT DISTINCT agent FROM posaidon.voting_desk.votes) a
LEFT JOIN (SELECT * FROM posaidon.voting_desk.agent_weights
           QUALIFY row_number() OVER (PARTITION BY agent ORDER BY set_at DESC) = 1) w ON w.agent = a.agent;

-- 3. Decisions: one row per vote of the desk -------------------------------------------------------------
CREATE OR REPLACE VIEW posaidon.ontology.desk_decision_metrics
WITH METRICS LANGUAGE YAML AS $$
version: 1.1
comment: "What the voting desk decided on each proposed GBP/USD trade. An approved trade is only a passed vote: it can still be refused by the risk limits, and it is only ever traded on paper."
source: |
  SELECT decision_id, decided_at, outcome, reason, score, agreement, voters, challenge_severity, direction, strategy
  FROM posaidon.voting_desk.decisions
fields:
  - name: decision_origin
    expr: CASE WHEN strategy LIKE 'Trial%' OR strategy LIKE 'connection test%' THEN 'Asked by hand' ELSE 'Strategy signal' END
    display_name: Origin of the decision
    comment: "Asked by hand = a trial trade requested in the app or a notebook, or a test. Use only Strategy signal to judge the desk."
    synonyms: ['trial or real signal']
  - name: strategy
    expr: split(strategy, ' ')[0]
    display_name: Strategy
  - name: direction
    expr: direction
    display_name: Direction
    comment: "long = buy GBP/USD, short = sell GBP/USD."
  - name: outcome
    expr: outcome
    display_name: Outcome
    comment: "TRADE when the vote passed; NO_TRADE when it did not."
  - name: challenge_severity
    expr: challenge_severity
    display_name: Challenger severity
    comment: "How serious the Challenger rated its own case against the trade."
  - name: decision_date
    expr: to_date(decided_at)
    display_name: Decision date (UTC)
measures:
  - name: decisions
    expr: COUNT(*)
    display_name: Decisions
  - name: approved
    expr: COUNT_IF(outcome = 'TRADE')
    display_name: Approved by the vote
  - name: approval_rate
    expr: COUNT_IF(outcome = 'TRADE') / COUNT(*)
    display_name: Approval rate
    comment: "Share of proposed trades that passed the vote."
    format:
      type: percentage
      decimal_places:
        type: exact
        places: 1
  - name: avg_score
    expr: AVG(score)
    display_name: Average score
    comment: "Score runs from -1 (against the trade) to +1 (for it). A trade needs at least +0.35."
  - name: avg_agreement
    expr: AVG(agreement)
    display_name: Average agreement
    comment: "Share of the voting weight that agreed with the trade. A trade needs at least 60%."
    format:
      type: percentage
      decimal_places:
        type: exact
        places: 1
$$;

-- 4. Back-tests: the newest review of each strategy ----------------------------------------------
CREATE OR REPLACE VIEW posaidon.ontology.strategy_backtest_metrics
WITH METRICS LANGUAGE YAML AS $$
version: 1.1
comment: "Newest back-test of each strategy on past GBP/USD prices, after 2 pips of cost per trade. Past prices, not paper trades: never mix these figures with paper_trading_metrics."
source: |
  SELECT * FROM posaidon.voting_desk.strategy_reviews
  QUALIFY row_number() OVER (PARTITION BY strategy ORDER BY reviewed_at DESC) = 1
fields:
  - name: strategy
    expr: strategy
    display_name: Strategy
  - name: version
    expr: version
    display_name: Version
  - name: gate
    expr: status
    display_name: Back-test gate
    comment: "passed needs at least 100 trades, a profit in both halves of the period and a t-value of at least 2."
    synonyms: ['back-test status']
  - name: t_value
    expr: t_stat
    display_name: t-value
    comment: "How many standard errors the average result is away from zero. Below 2 the result may be luck."
  - name: first_price
    expr: to_date(first_bar)
    display_name: First price used
  - name: last_price
    expr: to_date(last_bar)
    display_name: Last price used
measures:
  - name: backtest_trades
    expr: SUM(trades)
    display_name: Back-test trades
  - name: backtest_win_rate
    expr: SUM(win_rate * trades) / SUM(trades)
    display_name: Back-test win rate
    format:
      type: percentage
      decimal_places:
        type: exact
        places: 1
  - name: backtest_net_pips
    expr: SUM(net_pips)
    display_name: Back-test pips after costs
  - name: backtest_avg_r
    expr: SUM(avg_r * trades) / SUM(trades)
    display_name: Back-test average R per trade
    comment: "R is the amount risked on one trade. +0.10 R means a tenth of the risk was earned on average."
$$;
