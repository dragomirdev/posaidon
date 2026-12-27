# Databricks notebook source
"""
03_synced_tables.py – serve the strategy versions to Lakebase (run once)

Purpose
    Creates the read-only synced table trading_live.strategy_live in the
    Lakebase project, a copy of posaidon.config.strategy_config that the live
    session reads in milliseconds.

    The other synced table, features_live, depends on the chart timeframe, so
    05_switch_timeframe.py creates it (and re-creates it whenever the
    timeframe changes). Run that job next.

Sync policy (chosen for the free Databricks account)
    SNAPSHOT: the table is tiny and changes only when a version is promoted;
    the morning job and the promote job sync it. It never runs continuously.
    12_sync_tables.py finds the sync pipeline by itself, so there is nothing
    to copy by hand.

Notes
    Uses the Lakebase projects API (w.postgres). Check the class names against
    the Databricks SDK version in your workspace.

Parameters (job widgets)
    lakebase_catalog : Unity Catalog catalog registered for the Lakebase database
    lakebase_branch  : projects/<project-id>/branches/<branch-id>
    postgres_database: the Postgres database, usually databricks_postgres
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

w = WorkspaceClient()
LB_CATALOG = dbutils.widgets.get("lakebase_catalog")
NAME = f"{LB_CATALOG}.trading_live.strategy_live"

w.postgres.create_synced_table(
    synced_table=SyncedTable(spec=SyncedTableSyncedTableSpec(
        source_table_full_name="posaidon.config.strategy_config",
        branch=dbutils.widgets.get("lakebase_branch"),
        primary_key_columns=["strategy_id", "version"],
        scheduling_policy=Policy.SNAPSHOT,
        postgres_database=dbutils.widgets.get("postgres_database"),
        create_database_objects_if_missing=True,
    )),
    synced_table_id=NAME,
).wait()
status = w.postgres.get_synced_table(name=NAME).status
print(f"created {NAME} (SNAPSHOT), pipeline {status.pipeline_id}")
