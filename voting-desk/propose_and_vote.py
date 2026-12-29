# Databricks notebook source
# MAGIC %md
# MAGIC # Strategy desk: propose trades, then vote
# MAGIC 3 hourly strategies look for a fresh GBP/USD signal, and the 9 AI agents vote on each one. No order is placed.
# MAGIC The 4th, EMA 5/8/13, works on 5-minute candles and needs a job of its own: see the README of this folder.
# MAGIC The first run also back-tests the strategies and saves the result. Set `review` to **yes** about once a month to repeat it.
# MAGIC Run it a few minutes after an hour closes, on a weekday, after `load_bronze`.

# COMMAND ----------

# MAGIC %pip install -q -U databricks-sdk

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

dbutils.widgets.text("bronze", "posaidon.bronze")
dbutils.widgets.text("desk", "posaidon.voting_desk")
dbutils.widgets.dropdown("review", "no", ["no", "yes"])

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from run_strategies import once
from voting_desk.store import SqlStore

w = WorkspaceClient()
warehouse = next(iter(w.warehouses.list())).id      # the Free Edition has one
bronze, desk = dbutils.widgets.get("bronze"), dbutils.widgets.get("desk")
store = SqlStore(w, warehouse, bronze, desk)
store.create_tables()
first_run = not store.sql(f"SELECT 1 FROM {desk}.strategy_reviews LIMIT 1")
if once(w, bronze, desk, warehouse, review=first_run or dbutils.widgets.get("review") == "yes"):
    raise RuntimeError("A vote failed. The error is printed above.")
