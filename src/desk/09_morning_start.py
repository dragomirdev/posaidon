# Databricks notebook source
"""
09_morning_start.py – get the desk ready before each session

Purpose
    Runs at 09:00 New York (14:00 UK) on weekdays, before the session. On the
    free Databricks account, apps stop automatically 24 hours after they were
    started, so this job starts the MCP apps the agents need. A following task
    in the same job then syncs strategy_live, so the day starts with the live
    version that was promoted overnight.

Parameters (job widgets)
    apps : comma-separated app names, for example
           posaidon-desk-mcp,posaidon-rag-mcp
"""
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()


# -----------------------------------------------------------------------------
# ensure_running
# Starts an app if it is not running, and waits until it is.
#
# Parameters
#   name : the app's name in the workspace
#
# Returns
#   Nothing. Raises an error if the app cannot be started.
# -----------------------------------------------------------------------------
def ensure_running(name: str) -> None:
    state = w.apps.get(name=name).compute_status.state.value
    if state == "ACTIVE":
        print(f"{name}: already running")
        return
    w.apps.start(name=name).result()
    print(f"{name}: started")


for app_name in [a.strip() for a in dbutils.widgets.get("apps").split(",") if a.strip()]:
    ensure_running(app_name)
