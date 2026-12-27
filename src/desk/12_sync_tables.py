# Databricks notebook source
"""
12_sync_tables.py – push the latest Delta rows into Lakebase

Purpose
    Starts the sync pipeline of one or more Lakebase synced tables and waits
    until each has finished. The desk job runs it for features_live right
    after the new features are written; the morning and promote jobs run it
    for strategy_live.

Why
    On the free Databricks account the synced tables are not continuous, so
    they are refreshed exactly when new data is ready. That keeps the number
    of running pipelines and the compute use as low as possible.

Parameters (job widgets)
    lakebase_catalog : Unity Catalog catalog registered for the Lakebase database
    tables           : comma-separated synced tables, for example features_live
"""

# COMMAND ----------
# MAGIC %pip install -q --upgrade databricks-sdk

# COMMAND ----------
import time

from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
LB_CATALOG = dbutils.widgets.get("lakebase_catalog")


# -----------------------------------------------------------------------------
# sync_table
# Starts one synced table's sync pipeline and waits for the update to finish.
#
# Parameters
#   name    : the synced table's name in trading_live, for example features_live
#   timeout : seconds to wait before giving up
#
# Returns
#   Nothing. Raises an error if the update fails or takes too long.
# -----------------------------------------------------------------------------
def sync_table(name: str, timeout: int = 180) -> None:
    full_name = f"{LB_CATALOG}.trading_live.{name}"
    pipeline_id = w.postgres.get_synced_table(name=full_name).status.pipeline_id
    update_id = w.pipelines.start_update(pipeline_id=pipeline_id).update_id
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = w.pipelines.get_update(pipeline_id=pipeline_id, update_id=update_id).update.state.value
        if state == "COMPLETED":
            print(f"{name}: synced")
            return
        if state in ("FAILED", "CANCELED"):
            raise RuntimeError(f"{name}: sync {state.lower()}")
        time.sleep(3)
    raise TimeoutError(f"{name}: sync did not finish in {timeout} s")


for table in [t.strip() for t in dbutils.widgets.get("tables").split(",") if t.strip()]:
    sync_table(table)
