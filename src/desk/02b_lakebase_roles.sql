-- =============================================================================
-- 02b_lakebase_roles.sql
-- Separates the independent risk service from the rest of the desk inside
-- Lakebase (PostgreSQL). Run once, after 02_lakebase_tables.sql, connected to
-- the Lakebase database as its owner. Safe to run again.
--
-- Three group roles (no login of their own):
--   posaidon_desk   : the decision cycle job - writes decisions, votes, orders,
--                     fills, positions and human actions; creates the day's row
--                     and counts trades
--   posaidon_risk   : the posaidon-risk app - the ONLY role that may insert
--                     into risk_check and change the day's result, halt level
--                     and status in session_day
--   posaidon_reader : the MCP apps and the nightly copy - read only
--
-- Two layers of protection:
--   1. Privileges: the desk role is not granted INSERT on risk_check or UPDATE
--      on the risk columns of session_day.
--   2. Triggers: even an identity with full privileges on the tables (such as
--      the database owner) cannot write a risk check or change the halt level
--      unless it is a member of posaidon_risk. The halt level can never go
--      down during a day.
-- =============================================================================
SET search_path = trading_live;

-- Column added by the risk service app (for databases created before it)
ALTER TABLE risk_check ADD COLUMN IF NOT EXISTS units_allowed integer;

-- ---- Group roles ------------------------------------------------------------
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['posaidon_desk', 'posaidon_risk', 'posaidon_reader'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN', r);
    END IF;
  END LOOP;
END $$;

-- ---- Privileges ---------------------------------------------------------------
GRANT USAGE  ON SCHEMA trading_live TO posaidon_desk, posaidon_risk, posaidon_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA trading_live TO posaidon_desk, posaidon_risk, posaidon_reader;

-- desk: the register, except risk checks
GRANT INSERT ON decision_cycle, agent_vote, human_action, broker_order, fill, position TO posaidon_desk;
GRANT UPDATE ON position, broker_order TO posaidon_desk;
GRANT INSERT ON session_day TO posaidon_desk;
GRANT UPDATE (trades_count) ON session_day TO posaidon_desk;

-- risk: risk checks and the day's result and halt level
GRANT INSERT ON risk_check TO posaidon_risk;
GRANT INSERT ON session_day TO posaidon_risk;
GRANT UPDATE (daily_pnl_pct, halt_level, status) ON session_day TO posaidon_risk;

-- ---- Triggers: only the risk service writes risk decisions -------------------
CREATE OR REPLACE FUNCTION trading_live.only_risk_service() RETURNS trigger AS $$
BEGIN
  IF NOT pg_has_role(session_user, 'posaidon_risk', 'MEMBER') THEN
    RAISE EXCEPTION 'only the risk service (role posaidon_risk) may write to %', TG_TABLE_NAME;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS risk_check_only_risk ON trading_live.risk_check;
CREATE TRIGGER risk_check_only_risk BEFORE INSERT ON trading_live.risk_check
  FOR EACH ROW EXECUTE FUNCTION trading_live.only_risk_service();

CREATE OR REPLACE FUNCTION trading_live.guard_session_day() RETURNS trigger AS $$
BEGIN
  IF (NEW.daily_pnl_pct, NEW.halt_level, NEW.status)
       IS DISTINCT FROM (OLD.daily_pnl_pct, OLD.halt_level, OLD.status)
     AND NOT pg_has_role(session_user, 'posaidon_risk', 'MEMBER') THEN
    RAISE EXCEPTION 'only the risk service may change the day''s result, halt level or status';
  END IF;
  IF NEW.halt_level < OLD.halt_level THEN
    RAISE EXCEPTION 'the halt level never goes down during a day';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS session_day_guard ON trading_live.session_day;
CREATE TRIGGER session_day_guard BEFORE UPDATE ON trading_live.session_day
  FOR EACH ROW EXECUTE FUNCTION trading_live.guard_session_day();

-- ---- Members: map each Databricks identity to its group role -----------------
-- Each identity first needs a Postgres role of its own. Add it in the Lakebase
-- project (Roles -> Add role), or with the databricks_auth extension:
--   CREATE EXTENSION IF NOT EXISTS databricks_auth;
--   SELECT databricks_create_role('<application ID of the posaidon-risk app>', 'SERVICE_PRINCIPAL');
-- The application IDs are on each app's page (Authorization -> service principal).
-- Then replace the placeholders and run:
--
-- GRANT posaidon_risk   TO "<application ID of the posaidon-risk app>";
-- GRANT posaidon_desk   TO "<identity that runs posaidon-desk-cycle>";
-- GRANT posaidon_reader TO "<application ID of the posaidon-desk-mcp app>",
--                          "<application ID of the posaidon-rag-mcp app>",
--                          "<identity that runs posaidon-desk-nightly>";
--
-- Never grant posaidon_risk to the identity that runs the decision cycle.
