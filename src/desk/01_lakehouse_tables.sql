-- =============================================================================
-- 01_lakehouse_tables.sql
-- Creates the Delta tables of the posaidon catalog: six schemas for market
-- data, features, strategy versions, the decision history and research.
-- Run once in a SQL warehouse. Every statement is safe to re-run.
-- =============================================================================
CREATE CATALOG IF NOT EXISTS posaidon;
USE CATALOG posaidon;
CREATE SCHEMA IF NOT EXISTS bronze;     -- raw data exactly as received
CREATE SCHEMA IF NOT EXISTS silver;     -- clean, de-duplicated data
CREATE SCHEMA IF NOT EXISTS gold;       -- features used for decisions
CREATE SCHEMA IF NOT EXISTS config;     -- strategy versions
CREATE SCHEMA IF NOT EXISTS history;    -- the decision register, copied from Lakebase
CREATE SCHEMA IF NOT EXISTS research;   -- backtests and outcomes

-- -----------------------------------------------------------------------------
-- bronze.fx_bars_raw
-- What it is : every price message received from the data feed.
-- Purpose    : keep the raw input unchanged, so bars can be rebuilt or audited.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bronze.fx_bars_raw (
  ingest_ts  TIMESTAMP NOT NULL,   -- when Posaidon received the message (UTC)
  source     STRING    NOT NULL,   -- name of the data feed
  symbol     STRING    NOT NULL,   -- instrument as the feed names it, for example GBPUSD
  payload    STRING    NOT NULL    -- the message as raw JSON
);

-- -----------------------------------------------------------------------------
-- bronze.market_events_raw
-- What it is : raw news, central-bank and economic-calendar items.
-- Purpose    : the input for silver.market_events, kept for replay.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bronze.market_events_raw (
  ingest_ts  TIMESTAMP NOT NULL,   -- when Posaidon received the item (UTC)
  source     STRING    NOT NULL,   -- name of the calendar or news feed
  payload    STRING    NOT NULL    -- the item as raw JSON
);

-- -----------------------------------------------------------------------------
-- silver.fx_bars_5m
-- What it is : clean 5-minute OHLC bars, one row per instrument and bar.
-- Purpose    : the trusted price history for features, backtests and outcomes.
--              Bars that fail the quality rules never reach this table.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.fx_bars_5m (
  instrument   STRING        NOT NULL, -- GBPUSD
  bar_ts       TIMESTAMP     NOT NULL, -- bar open time (UTC); the bar covers 5 minutes
  open         DECIMAL(10,5) NOT NULL, -- first price of the bar
  high         DECIMAL(10,5) NOT NULL, -- highest price of the bar
  low          DECIMAL(10,5) NOT NULL, -- lowest price of the bar
  close        DECIMAL(10,5) NOT NULL, -- last price of the bar
  volume       BIGINT,                 -- tick volume, if the feed provides it
  source       STRING        NOT NULL, -- data feed the bar came from
  is_complete  BOOLEAN       NOT NULL, -- TRUE once the 5 minutes have ended
  bar_date     DATE GENERATED ALWAYS AS (CAST(bar_ts AS DATE)), -- partition column
  CONSTRAINT fx_bars_5m_pk PRIMARY KEY (instrument, bar_ts)
) PARTITIONED BY (bar_date);

-- -----------------------------------------------------------------------------
-- silver.market_events
-- What it is : clean scheduled releases and events, one row per event.
-- Purpose    : what the agents reason about, and the calendar used by the
--              get_upcoming_events tool in Part 7.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.market_events (
  event_id  STRING    NOT NULL,      -- stable ID of the event
  event_ts  TIMESTAMP NOT NULL,      -- scheduled time (UTC)
  type      STRING    NOT NULL,      -- macro_release, central_bank, speech, ...
  country   STRING    NOT NULL,      -- GB or US
  title     STRING    NOT NULL,      -- for example "UK CPI y/y"
  actual    STRING,                  -- released value; NULL until the release
  forecast  STRING,                  -- consensus forecast before the release
  previous  STRING,                  -- the previous period's value
  CONSTRAINT market_events_pk PRIMARY KEY (event_id)
);

-- -----------------------------------------------------------------------------
-- gold.features_5m
-- What it is : the 5-minute bars with every indicator the strategy uses.
-- Purpose    : the one feature table for both live trading (through the
--              Lakebase synced table features_live) and backtests. Change data
--              feed is on because the synced table needs it.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gold.features_5m (
  instrument    STRING        NOT NULL, -- GBPUSD
  bar_ts        TIMESTAMP     NOT NULL, -- bar open time (UTC)
  open          DECIMAL(10,5) NOT NULL, -- bar open
  high          DECIMAL(10,5) NOT NULL, -- bar high
  low           DECIMAL(10,5) NOT NULL, -- bar low
  close         DECIMAL(10,5) NOT NULL, -- bar close
  ema_5         DOUBLE        NOT NULL, -- 5-bar exponential moving average of the close
  ema_8         DOUBLE        NOT NULL, -- 8-bar EMA
  ema_13        DOUBLE        NOT NULL, -- 13-bar EMA
  atr_14        DOUBLE        NOT NULL, -- 14-bar Average True Range, in price units
  adx_14        DOUBLE        NOT NULL, -- 14-bar ADX: trend strength
  plus_di       DOUBLE        NOT NULL, -- +DI: strength of up-moves (percent)
  minus_di      DOUBLE        NOT NULL, -- -DI: strength of down-moves (percent)
  session_flag  BOOLEAN       NOT NULL, -- TRUE if the bar lies in 09:30-17:00 New York
  CONSTRAINT features_5m_pk PRIMARY KEY (instrument, bar_ts)
) TBLPROPERTIES (delta.enableChangeDataFeed = true);

-- -----------------------------------------------------------------------------
-- config.strategy_config
-- What it is : every version of every strategy, with its status.
-- Purpose    : the versioned rules. Backtests read any version; the version
--              with status 'live' is what trades. Change data feed is on
--              because the Lakebase synced table strategy_live needs it.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS config.strategy_config (
  strategy_id  STRING    NOT NULL,   -- for example gbpusd_ema_5_8_13
  version      INT       NOT NULL,   -- version number from the YAML file
  params       STRING    NOT NULL,   -- all parameters of the version, as JSON
  status       STRING    NOT NULL,   -- draft, backtested, live or retired
  git_commit   STRING,               -- commit of the YAML file in Git
  created_by   STRING    NOT NULL,   -- who registered the version (person or Codex)
  created_at   TIMESTAMP NOT NULL,   -- when it was registered (UTC)
  approved_by  STRING,               -- the human who promoted it to live
  approved_at  TIMESTAMP,            -- when it was promoted (UTC)
  CONSTRAINT strategy_config_pk PRIMARY KEY (strategy_id, version),
  CONSTRAINT status_ok CHECK (status IN ('draft', 'backtested', 'live', 'retired'))
) TBLPROPERTIES (delta.enableChangeDataFeed = true);

-- -----------------------------------------------------------------------------
-- history.* – the decision register, copied from Lakebase after 22:00
-- What they are : the same tables as in Lakebase, plus trade_date.
-- Purpose       : the permanent record for the learning lab, audits and time
--                 travel. Partitioned by trade date.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS history.decision_cycle (
  cycle_id          STRING    NOT NULL, -- ID of the 5-minute decision
  session_date      DATE      NOT NULL, -- trading day (New York date)
  bar_ts            TIMESTAMP NOT NULL, -- the bar the decision was made on (UTC)
  instrument        STRING    NOT NULL, -- GBPUSD
  strategy_id       STRING    NOT NULL, -- strategy that produced the candidate
  strategy_version  INT       NOT NULL, -- its version: links to config.strategy_config
  candidate_side    STRING,             -- BUY, SELL, or NULL if no setup
  entry             DECIMAL(10,5),      -- proposed entry price
  stop              DECIMAL(10,5),      -- proposed stop loss
  target            DECIMAL(10,5),      -- proposed take profit
  final_decision    STRING    NOT NULL, -- BUY, SELL or HOLD
  decided_at        TIMESTAMP NOT NULL, -- when the decision was recorded (UTC)
  trade_date        DATE      NOT NULL  -- partition column
) PARTITIONED BY (trade_date);

CREATE TABLE IF NOT EXISTS history.agent_vote (
  vote_id        STRING    NOT NULL,    -- ID of the vote
  cycle_id       STRING    NOT NULL,    -- the decision it belongs to
  agent_name     STRING    NOT NULL,    -- which agent voted
  model_version  STRING,                -- model behind the agent
  vote           STRING    NOT NULL,    -- BUY, SELL or HOLD
  confidence     DECIMAL(4,3),          -- 0 to 1
  reason         STRING,                -- the agent's short explanation
  trace_id       STRING,                -- MLflow trace with the full prompt and tool calls
  trade_date     DATE      NOT NULL     -- partition column
) PARTITIONED BY (trade_date);

CREATE TABLE IF NOT EXISTS history.risk_check (
  cycle_id       STRING    NOT NULL,    -- the decision that was checked
  daily_pnl_pct  DECIMAL(6,3),          -- day's profit or loss at the time, in percent
  limit_level    INT,                   -- 0 = no limit reached, 1/2/3 = the 1%/2%/3% level
  approved       BOOLEAN   NOT NULL,    -- the risk service's verdict
  veto_reason    STRING,                -- why it vetoed, if it did
  units_allowed  INT,                   -- size the risk service allowed
  checked_at     TIMESTAMP NOT NULL,    -- when the check ran (UTC)
  trade_date     DATE      NOT NULL     -- partition column
) PARTITIONED BY (trade_date);

CREATE TABLE IF NOT EXISTS history.human_action (
  action_id   STRING    NOT NULL,       -- ID of the action
  cycle_id    STRING    NOT NULL,       -- the decision acted on
  action      STRING    NOT NULL,       -- taken or skipped
  channel     STRING,                   -- tradingview, telegram or console
  acted_at    TIMESTAMP NOT NULL,       -- when the human acted (UTC)
  trade_date  DATE      NOT NULL        -- partition column
) PARTITIONED BY (trade_date);

CREATE TABLE IF NOT EXISTS history.broker_order (
  order_id         STRING    NOT NULL,  -- Posaidon's order ID
  cycle_id         STRING,              -- decision that caused it (NULL for exits)
  position_id      STRING    NOT NULL,  -- the trade it opens or closes
  broker_order_id  STRING,              -- the broker's own order ID
  side             STRING    NOT NULL,  -- BUY or SELL
  units            INT       NOT NULL,  -- position size in units of GBP
  order_type       STRING    NOT NULL,  -- market, stop or limit
  stop_price       DECIMAL(10,5),       -- stop price, for stop orders
  limit_price      DECIMAL(10,5),       -- limit price, for limit orders
  status           STRING    NOT NULL,  -- submitted, filled, cancelled or rejected
  submitted_at     TIMESTAMP NOT NULL,  -- when it was sent (UTC)
  trade_date       DATE      NOT NULL   -- partition column
) PARTITIONED BY (trade_date);

CREATE TABLE IF NOT EXISTS history.fill (
  fill_id     STRING        NOT NULL,   -- ID of the fill
  order_id    STRING        NOT NULL,   -- the order that was filled
  price       DECIMAL(10,5) NOT NULL,   -- execution price
  units       INT           NOT NULL,   -- units filled
  fee         DECIMAL(10,2),            -- commission, in account currency
  filled_at   TIMESTAMP     NOT NULL,   -- execution time (UTC)
  trade_date  DATE          NOT NULL    -- partition column
) PARTITIONED BY (trade_date);

CREATE TABLE IF NOT EXISTS history.position (
  position_id    STRING        NOT NULL, -- ID of the trade
  instrument     STRING        NOT NULL, -- GBPUSD
  side           STRING        NOT NULL, -- BUY or SELL
  units          INT           NOT NULL, -- size in units of GBP
  entry_price    DECIMAL(10,5) NOT NULL, -- fill price at entry
  stop_price     DECIMAL(10,5) NOT NULL, -- last stop level
  target_price   DECIMAL(10,5) NOT NULL, -- take-profit level
  trailing_stop  DECIMAL(10,5),          -- last trailing level, if it was activated
  opened_at      TIMESTAMP     NOT NULL, -- entry time (UTC)
  closed_at      TIMESTAMP,              -- exit time (UTC)
  exit_price     DECIMAL(10,5),          -- fill price at exit
  exit_reason    STRING,                 -- stop, target or end_of_session
  pnl            DECIMAL(12,2),          -- result in account currency
  status         STRING        NOT NULL, -- open or closed
  trade_date     DATE          NOT NULL  -- partition column
) PARTITIONED BY (trade_date);

-- -----------------------------------------------------------------------------
-- research.backtest_run
-- What it is : one row per backtest, linked to its MLflow run.
-- Purpose    : compare strategy versions on the same history before promotion.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS research.backtest_run (
  run_id        STRING        NOT NULL, -- MLflow run ID
  strategy_id   STRING        NOT NULL, -- strategy tested
  version       INT           NOT NULL, -- version tested
  period_start  TIMESTAMP     NOT NULL, -- first bar of the test (UTC)
  period_end    TIMESTAMP     NOT NULL, -- last bar of the test (UTC)
  net_pips      DECIMAL(10,1) NOT NULL, -- total result after spread
  max_drawdown  DECIMAL(10,1) NOT NULL, -- worst peak-to-trough fall, in pips
  win_rate      DECIMAL(4,3)  NOT NULL, -- share of winning trades
  trades        INT           NOT NULL, -- number of trades
  CONSTRAINT backtest_run_pk PRIMARY KEY (run_id)
);

-- -----------------------------------------------------------------------------
-- research.backtest_trade
-- What it is : every simulated trade of every backtest.
-- Purpose    : compare simulated trades with the real ones, trade by trade.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS research.backtest_trade (
  run_id    STRING        NOT NULL,     -- the backtest it belongs to
  trade_no  INT           NOT NULL,     -- sequence number within the run
  entry_ts  TIMESTAMP     NOT NULL,     -- bar of entry (UTC)
  exit_ts   TIMESTAMP     NOT NULL,     -- bar of exit (UTC)
  side      STRING        NOT NULL,     -- BUY or SELL
  entry     DECIMAL(10,5) NOT NULL,     -- entry price including half the spread
  exit      DECIMAL(10,5) NOT NULL,     -- exit price
  pips      DECIMAL(10,1) NOT NULL,     -- result in pips
  exit_reason STRING      NOT NULL,     -- stop, target or end_of_session
  CONSTRAINT backtest_trade_pk PRIMARY KEY (run_id, trade_no)
);

-- -----------------------------------------------------------------------------
-- research.decision_outcome
-- What it is : what the market did after each decision.
-- Purpose    : teaches the learning lab which decisions and which agents were
--              right, and feeds the decision memory in Part 7.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS research.decision_outcome (
  cycle_id        STRING        NOT NULL, -- the decision measured
  move_1h_pips    DECIMAL(10,1),          -- close 1 hour later minus close at the decision
  move_4h_pips    DECIMAL(10,1),          -- the same after 4 hours
  would_have_pnl  DECIMAL(10,1),          -- pips the candidate would have made after 4h
  agents_right    BOOLEAN,                -- did the majority vote match the 4h move?
  CONSTRAINT decision_outcome_pk PRIMARY KEY (cycle_id)
);
