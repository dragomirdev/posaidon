-- =============================================================================
-- Lakebase (PostgreSQL), schema trading_live
-- Changes to the live session database for RAG. Run once.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- trading_live.agent_vote (existing table from Part 6)
-- Change  : add the evidence column, so every live vote records the passages
--           it was based on, in the same transaction as the vote.
-- -----------------------------------------------------------------------------
ALTER TABLE trading_live.agent_vote
  ADD COLUMN evidence_ids text[] NOT NULL DEFAULT '{}';   -- cited chunk IDs; empty if none

-- -----------------------------------------------------------------------------
-- trading_live.event_context
-- What it is : a cache of background passages for each scheduled release of
--              the day, filled five minutes before the session opens.
-- Purpose    : let the agents read event context in milliseconds, instead of
--              repeating the same searches every five minutes.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS trading_live.event_context (
  session_date  date        NOT NULL,                -- the trading day the cache belongs to
  event_id      text        NOT NULL,                -- ID of the event in silver.market_events
  event_ts      timestamptz NOT NULL,                -- scheduled time of the release
  title         text        NOT NULL,                -- event name, for example UK CPI
  chunk_ids     text[]      NOT NULL,                -- passages found for the event
  context       jsonb       NOT NULL,                -- the passages as returned by the search
  fetched_at    timestamptz NOT NULL DEFAULT now(),  -- when the cache row was written
  PRIMARY KEY (session_date, event_id)
);
