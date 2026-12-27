# Databricks notebook source
"""
05_switch_timeframe.py – move the desk to another chart timeframe

Purpose
    Prepares everything that depends on the bar length when you change the
    bundle variable `timeframe` (5m, 15m, 1h, 4h or 1d):
      1. creates the timeframe's Silver and Gold tables if they do not exist,
         with the same columns as the 5-minute tables;
      2. points the agents' get_latest_features tool at the new Gold table;
      3. re-creates the Lakebase synced table features_live from the new Gold
         table and runs its first sync.
    The data already collected for other timeframes stays in their own tables,
    so you can switch back at any time.

When to run it
    Outside the session, after changing `timeframe` and `desk_schedule` in
    databricks.yml and deploying. Then register, backtest and promote a
    strategy version with the same timeframe: the decision cycle refuses to
    trade a version made for another bar length.

Parameters (job widgets)
    timeframe         : the new timeframe: 5m, 15m, 1h, 4h or 1d
    lakebase_catalog  : Unity Catalog catalog registered for the Lakebase database
    lakebase_branch   : projects/<project-id>/branches/<branch-id>
    postgres_database : the Postgres database, usually databricks_postgres
"""

# COMMAND ----------
# MAGIC %pip install -q --upgrade databricks-sdk

# COMMAND ----------
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.postgres import (
    SyncedTable,
    SyncedTableSyncedTableSpec,
    SyncedTableSyncedTableSpecSyncedTableSchedulingPolicy as Policy,
)

import timeframes

w = WorkspaceClient()
TIMEFRAME = timeframes.check(dbutils.widgets.get("timeframe"))
LB_CATALOG = dbutils.widgets.get("lakebase_catalog")
BRANCH = dbutils.widgets.get("lakebase_branch")
DATABASE = dbutils.widgets.get("postgres_database")
BARS = timeframes.bars_table(TIMEFRAME)
FEATURES = timeframes.features_table(TIMEFRAME)
FEATURES_LIVE = f"{LB_CATALOG}.trading_live.features_live"


# -----------------------------------------------------------------------------
# create_tables
# Creates the timeframe's Silver and Gold tables with the same columns,
# constraints and settings as the 5-minute tables, and keeps change data feed
# on for Gold (the synced table needs it).
#
# Parameters
#   none
#
# Returns
#   Nothing.
# -----------------------------------------------------------------------------
def create_tables() -> None:
    if TIMEFRAME == "5m":
        return                                   # created by 01_lakehouse_tables.sql
    spark.sql(f"CREATE TABLE IF NOT EXISTS {BARS} LIKE posaidon.silver.fx_bars_5m")
    spark.sql(f"CREATE TABLE IF NOT EXISTS {FEATURES} LIKE posaidon.gold.features_5m")
    spark.sql(f"ALTER TABLE {FEATURES} SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")


# -----------------------------------------------------------------------------
# point_agent_tool
# Re-creates the agents' get_latest_features tool so it reads the new
# timeframe's Gold table.
#
# Parameters
#   none
#
# Returns
#   Nothing.
# -----------------------------------------------------------------------------
def point_agent_tool() -> None:
    spark.sql(f"""
        CREATE OR REPLACE FUNCTION posaidon.gold.get_latest_features(
          instrument_name STRING COMMENT 'Instrument, for example GBPUSD'
        )
        RETURNS TABLE (instrument STRING, bar_ts TIMESTAMP, close DECIMAL(10,5),
                       ema_5 DOUBLE, ema_8 DOUBLE, ema_13 DOUBLE, atr_14 DOUBLE,
                       adx_14 DOUBLE, plus_di DOUBLE, minus_di DOUBLE)
        COMMENT 'The last {TIMEFRAME} bar with EMA 5/8/13, ATR 14 and ADX 14. Read-only.'
        RETURN
          SELECT instrument, bar_ts, close, ema_5, ema_8, ema_13, atr_14, adx_14, plus_di, minus_di
          FROM {FEATURES}
          WHERE instrument = instrument_name
          ORDER BY bar_ts DESC
          LIMIT 1
    """)
    spark.sql(f"GRANT SELECT ON TABLE {FEATURES} TO `posaidon-agents`")


# -----------------------------------------------------------------------------
# repoint_features_live
# Replaces the Lakebase synced table features_live with one that copies the
# new timeframe's Gold table, then runs its first sync.
#
# Parameters
#   none
#
# Returns
#   Nothing.
# -----------------------------------------------------------------------------
def repoint_features_live() -> None:
    try:
        w.postgres.delete_synced_table(name=FEATURES_LIVE).wait()
    except Exception as exc:                     # not there yet: nothing to delete
        print(f"no existing features_live to delete ({type(exc).__name__})")
    w.postgres.create_synced_table(
        synced_table=SyncedTable(spec=SyncedTableSyncedTableSpec(
            source_table_full_name=FEATURES,
            branch=BRANCH,
            primary_key_columns=["instrument", "bar_ts"],
            scheduling_policy=Policy.TRIGGERED,
            postgres_database=DATABASE,
            create_database_objects_if_missing=True,
        )),
        synced_table_id=FEATURES_LIVE,
    ).wait()
    pipeline_id = w.postgres.get_synced_table(name=FEATURES_LIVE).status.pipeline_id
    w.pipelines.start_update(pipeline_id=pipeline_id)


create_tables()
point_agent_tool()
repoint_features_live()
print(f"desk switched to {TIMEFRAME}: {BARS} -> {FEATURES} -> {FEATURES_LIVE}")
