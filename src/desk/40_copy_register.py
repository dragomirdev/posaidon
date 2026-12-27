# Databricks notebook source
"""
40_copy_register.py – the day's register from Lakebase into Delta

Purpose
    Runs after 22:00 UK (17:00 New York) on trading days. Copies the day's
    decisions, votes, risk checks, human actions, orders, fills and trades from
    Lakebase into the posaidon.history tables, adding trade_date. Running it
    twice for the same day changes nothing, because every copy is a MERGE on
    the table's key.

Why not a continuous copy
    The register is small (at most a few hundred rows a day), so a nightly
    copy is simple and cheap, and the learning lab only needs it overnight.

Parameters (job widgets)
    trade_date : the day to copy (YYYY-MM-DD); empty means today in New York
    lakebase_host, lakebase_endpoint : the Lakebase project's connection details

Requires
    %pip install psycopg[binary]
"""

# COMMAND ----------
# MAGIC %pip install -q "psycopg[binary]" --upgrade databricks-sdk

# COMMAND ----------
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

import lakebase

spark.conf.set("spark.sql.session.timeZone", "UTC")
lakebase.configure_from_widgets(dbutils)
arg = dbutils.widgets.get("trade_date")
trade_date = (datetime.strptime(arg, "%Y-%m-%d").date() if arg
              else datetime.now(ZoneInfo("America/New_York")).date())

# table -> (key columns, SQL selecting the day's rows in Lakebase)
TABLES = {
    "decision_cycle": (["cycle_id"],
        "SELECT * FROM decision_cycle WHERE session_date = %(d)s"),
    "agent_vote": (["vote_id"],
        "SELECT v.* FROM agent_vote v JOIN decision_cycle c USING (cycle_id) "
        "WHERE c.session_date = %(d)s"),
    "risk_check": (["cycle_id"],
        "SELECT r.* FROM risk_check r JOIN decision_cycle c USING (cycle_id) "
        "WHERE c.session_date = %(d)s"),
    "human_action": (["action_id"],
        "SELECT h.* FROM human_action h JOIN decision_cycle c USING (cycle_id) "
        "WHERE c.session_date = %(d)s"),
    "position": (["position_id"],
        "SELECT * FROM position WHERE (opened_at AT TIME ZONE 'America/New_York')::date = %(d)s"),
    "broker_order": (["order_id"],
        "SELECT o.* FROM broker_order o JOIN position p USING (position_id) "
        "WHERE (p.opened_at AT TIME ZONE 'America/New_York')::date = %(d)s"),
    "fill": (["fill_id"],
        "SELECT f.* FROM fill f JOIN broker_order o USING (order_id) JOIN position p USING (position_id) "
        "WHERE (p.opened_at AT TIME ZONE 'America/New_York')::date = %(d)s"),
}


# -----------------------------------------------------------------------------
# read_day
# Reads one table's rows for the trading day from Lakebase.
#
# Parameters
#   conn  : an open psycopg connection to Lakebase
#   query : the SELECT for that table, with a %(d)s placeholder for the date
#
# Returns
#   A pandas DataFrame of the rows; UUIDs are converted to text and times to
#   UTC without time zone, as Delta expects.
# -----------------------------------------------------------------------------
def read_day(conn, query: str) -> pd.DataFrame:
    cur = conn.execute(query, {"d": trade_date})
    df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    for col in df.columns:
        if df[col].map(lambda x: hasattr(x, "hex") and not isinstance(x, (str, bytes))).any():
            df[col] = df[col].astype(str)                       # uuid -> text
        elif isinstance(df[col].dtype, pd.DatetimeTZDtype):
            df[col] = df[col].dt.tz_convert("UTC").dt.tz_localize(None)
    return df


with lakebase.connect(autocommit=True) as conn:
    for table, (keys, query) in TABLES.items():
        pdf = read_day(conn, query)
        if pdf.empty:
            continue
        target = spark.table(f"posaidon.history.{table}")
        sdf = spark.createDataFrame(pdf)
        # keep only the columns the history table has, in its order, plus trade_date
        sdf = sdf.selectExpr(*[f"CAST(`{f.name}` AS {f.dataType.simpleString()}) AS `{f.name}`"
                               if f.name != "trade_date" else f"DATE'{trade_date}' AS trade_date"
                               for f in target.schema if f.name in sdf.columns or f.name == "trade_date"])
        sdf.createOrReplaceTempView("day_rows")
        on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
        spark.sql(f"MERGE INTO posaidon.history.{table} t USING day_rows s ON {on} "
                  "WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
        print(f"{table}: {len(pdf)} rows for {trade_date}")
