# Databricks notebook source
"""
21_promote_strategy.py – make a backtested version live (human only)

Purpose
    The one way a strategy version goes live. In a single atomic update it
    sets the chosen version to 'live' with the approver's name and time, and
    retires the version that was live before. The Lakebase synced table
    strategy_live shows the change within seconds; the decision service uses
    it from the next bar.

Who may run it
    Only the human. Give CAN_MANAGE_RUN on this job to your own account and to
    no agent or service principal. The job records the name you enter as
    approved_by, and Unity Catalog audit logs record who actually ran it.

Rules
    - Only a version with status 'backtested' can be promoted.
    - Promote before 14:30 UK, so the version is fixed for the whole session.

Parameters (job widgets)
    strategy_id : strategy to promote, for example gbpusd_ema_5_8_13
    version     : version number to make live
    approver    : your name, stored as approved_by
"""
CATALOG = "posaidon"
strategy_id = dbutils.widgets.get("strategy_id")
version = int(dbutils.widgets.get("version"))
approver = dbutils.widgets.get("approver")

status = spark.sql(
    f"SELECT status FROM {CATALOG}.config.strategy_config "
    "WHERE strategy_id = :sid AND version = :v",
    args={"sid": strategy_id, "v": version}).collect()
if not status:
    raise ValueError(f"{strategy_id} version {version} is not registered")
if status[0]["status"] != "backtested":
    raise ValueError(f"only a backtested version can go live; this one is {status[0]['status']}")

# one statement: the new version goes live and the old live version retires
spark.sql(f"""
    UPDATE {CATALOG}.config.strategy_config
    SET status      = CASE WHEN version = :v THEN 'live' ELSE 'retired' END,
        approved_by = CASE WHEN version = :v THEN :who ELSE approved_by END,
        approved_at = CASE WHEN version = :v THEN current_timestamp() ELSE approved_at END
    WHERE strategy_id = :sid AND (version = :v OR status = 'live')
""", args={"sid": strategy_id, "v": version, "who": approver})
print(f"{strategy_id} version {version} is live, approved by {approver}")
