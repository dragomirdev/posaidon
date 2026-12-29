# Databricks notebook source
# MAGIC %md
# MAGIC # Strategy desk: propose trades, then vote
# MAGIC 3 rule-based strategies look for a fresh GBP/USD signal, and the 9 AI agents vote on each one. No order is placed.
# MAGIC Set `review` to **yes** the first time, then about once a month: it back-tests the strategies and saves the result.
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

w = WorkspaceClient()
warehouse = next(iter(w.warehouses.list())).id      # the Free Edition has one
if once(w, dbutils.widgets.get("bronze"), dbutils.widgets.get("desk"), warehouse, review=dbutils.widgets.get("review") == "yes"):
    raise RuntimeError("A vote failed. The error is printed above.")
