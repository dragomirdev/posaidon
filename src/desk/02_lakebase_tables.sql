-- =============================================================================
-- 02_lakebase_tables.sql
-- Creates the operational tables of the live session in Lakebase (PostgreSQL),
-- schema trading_live. The two synced tables (strategy_live, features_live)
-- are created by 03_synced_tables.py, not here.
-- Run once, connected to the Lakebase database as its owner.
-- =============================================================================
CREATE SCHEMA IF NOT EXISTS trading_live;
SET search_path = trading_live;

-- -----------------------------------------------------------------------------
-- session_day
-- What it is : one row per trading day.
-- Purpose    : the day's running profit or loss and any 1%/2%/3% halt, read
--              by the risk service before every trade.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS session_day (
  session_date   date          PRIMARY KEY,               -- trading day (New York date)
  status         text          NOT NULL DEFAULT 'open'    -- open, halted or closed
                 CHECK (status IN ('open', 'halted', 'closed')),
  daily_pnl_pct  numeric(6,3)  NOT NULL DEFAULT 0,        -- day's result in percent of equity
  halt_level     smallint      NOT NULL DEFAULT 0         -- 0 none, 1/2/3 = 1%/2%/3% loss reached
                 CHECK (halt_level BETWEEN 0 AND 3),
  trades_count   integer       NOT NULL DEFAULT 0         -- trades opened today
);

-- -----------------------------------------------------------------------------
-- decision_cycle
-- What it is : the heart of the register, one row per 5-minute decision.
-- Purpose    : records which rules saw which bar, what they proposed and what
--              the desk decided. Every vote, check, order and action links here.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS decision_cycle (
  cycle_id          uuid          PRIMARY KEY DEFAULT gen_random_uuid(), -- ID of the decision
  session_date      date          NOT NULL REFERENCES session_day,       -- trading day
  bar_ts            timestamptz   NOT NULL,       -- the bar decided on
  instrument        text          NOT NULL,       -- GBPUSD
  strategy_id       text          NOT NULL,       -- strategy that ran
  strategy_version  integer       NOT NULL,       -- its version
  candidate_side    text          CHECK (candidate_side IN ('BUY', 'SELL')), -- NULL if no setup
  entry             numeric(10,5),                -- proposed entry
  stop              numeric(10,5),                -- proposed stop loss
  target            numeric(10,5),                -- proposed take profit
  final_decision    text          NOT NULL        -- what the desk decided
                    CHECK (final_decision IN ('BUY', 'SELL', 'HOLD')),
  decided_at        timestamptz   NOT NULL DEFAULT now(), -- when it was recorded
  UNIQUE (instrument, bar_ts)                      -- one decision per bar, never two
);

-- -----------------------------------------------------------------------------
-- agent_vote
-- What it is : every agent's vote on every candidate.
-- Purpose    : who voted what and why; trace_id links to the full prompt and
--              tool calls in MLflow Tracing.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_vote (
  vote_id        uuid         PRIMARY KEY DEFAULT gen_random_uuid(), -- ID of the vote
  cycle_id       uuid         NOT NULL REFERENCES decision_cycle,    -- decision voted on
  agent_name     text         NOT NULL,                              -- which agent
  model_version  text,                                               -- model behind it
  vote           text         NOT NULL CHECK (vote IN ('BUY', 'SELL', 'HOLD')), -- the vote
  confidence     numeric(4,3) NOT NULL CHECK (confidence BETWEEN 0 AND 1),       -- 0 to 1
  reason         text         NOT NULL,                              -- short explanation
  trace_id       text                                                -- MLflow trace ID
);

-- -----------------------------------------------------------------------------
-- risk_check
-- What it is : the independent risk service's verdict on each decision.
-- Purpose    : proves that every trade passed the daily-loss limits. Only the
--              risk service app (role posaidon_risk) may insert rows: see
--              02b_lakebase_roles.sql. The desk trades only if a row exists.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS risk_check (
  cycle_id       uuid         PRIMARY KEY REFERENCES decision_cycle, -- decision checked
  daily_pnl_pct  numeric(6,3) NOT NULL,       -- day's result at the time, in percent
  limit_level    smallint     NOT NULL,       -- 0 none, 1/2/3 = limit reached
  approved       boolean      NOT NULL,       -- TRUE if the trade may go ahead
  veto_reason    text,                        -- why not, if vetoed
  units_allowed  integer,                     -- size the risk service allows (halved at the 1% level)
  checked_at     timestamptz  NOT NULL DEFAULT now() -- when the check ran
);

-- -----------------------------------------------------------------------------
-- human_action
-- What it is : the human's choice on a decision.
-- Purpose    : records whether a proposed trade was taken or skipped, and where.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS human_action (
  action_id  uuid        PRIMARY KEY DEFAULT gen_random_uuid(), -- ID of the action
  cycle_id   uuid        NOT NULL REFERENCES decision_cycle,    -- decision acted on
  action     text        NOT NULL CHECK (action IN ('taken', 'skipped')), -- the choice
  channel    text,                                              -- tradingview, telegram or console
  acted_at   timestamptz NOT NULL DEFAULT now()                 -- when the human acted
);

-- -----------------------------------------------------------------------------
-- position
-- What it is : open and closed trades.
-- Purpose    : the current trade and its stop; updated as the trailing stop
--              moves and when the trade closes.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS position (
  position_id    uuid          PRIMARY KEY DEFAULT gen_random_uuid(), -- ID of the trade
  instrument     text          NOT NULL,                    -- GBPUSD
  side           text          NOT NULL CHECK (side IN ('BUY', 'SELL')), -- direction
  units          integer       NOT NULL CHECK (units > 0),  -- size in units of GBP
  entry_price    numeric(10,5) NOT NULL,                    -- fill price at entry
  stop_price     numeric(10,5) NOT NULL,                    -- current stop
  target_price   numeric(10,5) NOT NULL,                    -- take-profit level
  trailing_stop  numeric(10,5),                             -- trailing level, once active
  opened_at      timestamptz   NOT NULL DEFAULT now(),      -- entry time
  closed_at      timestamptz,                               -- exit time
  exit_price     numeric(10,5),                             -- fill price at exit
  exit_reason    text,                                      -- stop, target or end_of_session
  pnl            numeric(12,2),                             -- result in account currency
  status         text          NOT NULL DEFAULT 'open'      -- open or closed
                 CHECK (status IN ('open', 'closed'))
);

-- -----------------------------------------------------------------------------
-- broker_order
-- What it is : every order sent to the broker's paper account.
-- Purpose    : links each order to its decision and its trade.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS broker_order (
  order_id         uuid          PRIMARY KEY DEFAULT gen_random_uuid(), -- Posaidon's order ID
  cycle_id         uuid          REFERENCES decision_cycle,  -- decision behind it; NULL for exits
  position_id      uuid          NOT NULL REFERENCES position, -- trade it opens or closes
  broker_order_id  text,                                     -- the broker's own ID
  side             text          NOT NULL CHECK (side IN ('BUY', 'SELL')), -- direction
  units            integer       NOT NULL CHECK (units > 0), -- size
  order_type       text          NOT NULL CHECK (order_type IN ('market', 'stop', 'limit')),
  stop_price       numeric(10,5),                            -- for stop orders
  limit_price      numeric(10,5),                            -- for limit orders
  status           text          NOT NULL                    -- order state
                   CHECK (status IN ('submitted', 'filled', 'cancelled', 'rejected')),
  submitted_at     timestamptz   NOT NULL DEFAULT now()      -- when it was sent
);

-- -----------------------------------------------------------------------------
-- fill
-- What it is : what the broker actually executed.
-- Purpose    : the true prices and fees behind every trade.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fill (
  fill_id    uuid          PRIMARY KEY DEFAULT gen_random_uuid(), -- ID of the fill
  order_id   uuid          NOT NULL REFERENCES broker_order,      -- order filled
  price      numeric(10,5) NOT NULL,                              -- execution price
  units      integer       NOT NULL,                              -- units filled
  fee        numeric(10,2) NOT NULL DEFAULT 0,                    -- commission
  filled_at  timestamptz   NOT NULL DEFAULT now()                 -- execution time
);

-- ---- Indexes that follow the queries ----------------------------------------
CREATE INDEX IF NOT EXISTS decision_cycle_day_bar ON decision_cycle (session_date, bar_ts);
CREATE INDEX IF NOT EXISTS position_status       ON position (status);
CREATE INDEX IF NOT EXISTS agent_vote_cycle      ON agent_vote (cycle_id);

-- -----------------------------------------------------------------------------
-- Append-only register
-- Nothing is deleted from the register, and decisions, votes, risk checks,
-- human actions and fills are never changed: a correction is a new row.
-- position, broker_order (status) and session_day are allowed to change.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION '% on %.% is not allowed: the register is append-only',
                  TG_OP, TG_TABLE_SCHEMA, TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['decision_cycle', 'agent_vote', 'risk_check', 'human_action', 'fill'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS %I ON trading_live.%I', t || '_append_only', t);
    EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON trading_live.%I
                    FOR EACH ROW EXECUTE FUNCTION trading_live.forbid_change()', t || '_append_only', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['position', 'broker_order', 'session_day'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS %I ON trading_live.%I', t || '_no_delete', t);
    EXECUTE format('CREATE TRIGGER %I BEFORE DELETE ON trading_live.%I
                    FOR EACH ROW EXECUTE FUNCTION trading_live.forbid_change()', t || '_no_delete', t);
  END LOOP;
END $$;

-- -----------------------------------------------------------------------------
-- agent_facts
-- What it is : the live copy of posaidon.gold.agent_facts, one row per line of
--              evidence for the 9 voting agents (voting-desk/).
-- Purpose    : the agents vote on clean facts without waking a SQL warehouse.
--              intelligence-desk/refine_bronze replaces all rows every hour.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_facts (
  agent            text        NOT NULL,   -- the voting agent the line is for
  line_no          integer     NOT NULL,   -- its place in that agent's evidence, from 1
  kind             text        NOT NULL,   -- figure, headline, event or regime
  source           text        NOT NULL,   -- where the fact came from, for example fred
  series_id        text        NOT NULL,   -- the source's name for the series or feed
  observed_at      timestamptz NOT NULL,   -- the moment the fact describes
  value            double precision,       -- the newest figure, if it is one
  unit             text,                   -- its unit
  text             text        NOT NULL,   -- the line the agent reads, changes worked out
  detail           text,                   -- the regime's numbers, as JSON
  collector_ok_at  timestamptz NOT NULL,   -- when the collector last succeeded; old means abstain
  built_at         timestamptz NOT NULL,   -- when Gold was built
  PRIMARY KEY (agent, line_no)
);
