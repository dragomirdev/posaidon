# Databricks notebook source
# MAGIC %md
# MAGIC # Voting Desk: ask for a vote
# MAGIC The 9 AI agents vote on a long or a short GBP/USD trade. No app is needed. It only advises and places no order.
# MAGIC The votes are saved in the `desk` schema.

# COMMAND ----------

# MAGIC %pip install -q -U databricks-sdk

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

dbutils.widgets.text("bronze", "posaidon.bronze")
dbutils.widgets.text("desk", "posaidon.voting_desk")
dbutils.widgets.dropdown("direction", "long", ["long", "short"])

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from voting_desk.desk import as_text, run
from voting_desk.llm import DatabricksModel
from voting_desk.store import SqlStore

w = WorkspaceClient()
warehouse = next(iter(w.warehouses.list())).id      # the Free Edition has one
store = SqlStore(w, warehouse, dbutils.widgets.get("bronze"), dbutils.widgets.get("desk"))
store.create_tables()
print(as_text(run(store, DatabricksModel(w), direction=dbutils.widgets.get("direction"))))
