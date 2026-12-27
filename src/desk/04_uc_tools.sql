-- =============================================================================
-- 04_uc_tools.sql
-- Registers the two read-only agent tools that read Delta as Unity Catalog
-- functions. The Databricks managed MCP server exposes them to the agents at
--   https://<workspace>/api/2.0/mcp/functions/posaidon/config
--   https://<workspace>/api/2.0/mcp/functions/posaidon/gold
-- They read the Delta sources of the two synced tables, so they return the
-- same data the live session sees in Lakebase. get_open_position and
-- get_risk_status read the live register and are served by the desk MCP app.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- get_live_strategy
-- What it is : the live version of each strategy, with all its parameters.
-- Purpose    : lets an agent read the rules it is voting under, instead of
--              having them pasted into its prompt.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION posaidon.config.get_live_strategy()
RETURNS TABLE (
  strategy_id  STRING,      -- the strategy
  version      INT,         -- its live version
  params       STRING,      -- all parameters, as JSON
  approved_by  STRING,      -- who promoted it
  approved_at  TIMESTAMP    -- when it was promoted (UTC)
)
COMMENT 'The live strategy rules and their version. Read-only.'
RETURN
  SELECT strategy_id, version, params, approved_by, approved_at
  FROM posaidon.config.strategy_config
  WHERE status = 'live';

-- -----------------------------------------------------------------------------
-- get_latest_features
-- What it is : the most recent complete 5-minute bar with its indicators.
-- Purpose    : the market picture an agent votes on.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION posaidon.gold.get_latest_features(
  instrument_name STRING COMMENT 'Instrument, for example GBPUSD'
)
RETURNS TABLE (
  instrument  STRING,         -- the instrument
  bar_ts      TIMESTAMP,      -- bar open time (UTC)
  close       DECIMAL(10,5),  -- bar close
  ema_5       DOUBLE,         -- EMA 5
  ema_8       DOUBLE,         -- EMA 8
  ema_13      DOUBLE,         -- EMA 13
  atr_14      DOUBLE,         -- ATR 14, in price units
  adx_14      DOUBLE,         -- ADX 14
  plus_di     DOUBLE,         -- +DI
  minus_di    DOUBLE          -- -DI
)
COMMENT 'The last 5-minute bar with EMA 5/8/13, ATR 14 and ADX 14. Read-only.'
RETURN
  SELECT instrument, bar_ts, close, ema_5, ema_8, ema_13, atr_14, adx_14, plus_di, minus_di
  FROM posaidon.gold.features_5m
  WHERE instrument = instrument_name
  ORDER BY bar_ts DESC
  LIMIT 1;

-- ---- The agents may read gold and config, and write nothing ----------------
GRANT USE CATALOG ON CATALOG posaidon                            TO `posaidon-agents`;
GRANT USE SCHEMA  ON SCHEMA  posaidon.config                     TO `posaidon-agents`;
GRANT USE SCHEMA  ON SCHEMA  posaidon.gold                       TO `posaidon-agents`;
GRANT EXECUTE     ON FUNCTION posaidon.config.get_live_strategy  TO `posaidon-agents`;
GRANT EXECUTE     ON FUNCTION posaidon.gold.get_latest_features  TO `posaidon-agents`;
GRANT SELECT      ON TABLE    posaidon.config.strategy_config    TO `posaidon-agents`;
GRANT SELECT      ON TABLE    posaidon.gold.features_5m          TO `posaidon-agents`;
