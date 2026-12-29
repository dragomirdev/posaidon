# Databricks notebook source
# MAGIC %md
# MAGIC # Voting Desk: install the app
# MAGIC Creates the tables and the app `agent-bricks-voting-desk` from this folder. Safe to run again after an update.
# MAGIC The Free Edition allows 3 apps, so you need a free slot. Put your schemas in `app.yaml` first if they differ.

# COMMAND ----------

# MAGIC %pip install -q -U databricks-sdk

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

dbutils.widgets.text("gold", "posaidon.gold")
dbutils.widgets.text("desk", "posaidon.voting_desk")

# COMMAND ----------

import os

from databricks.sdk import WorkspaceClient

from install import install

print(install(WorkspaceClient(), dbutils.widgets.get("gold"), dbutils.widgets.get("desk"), os.getcwd()))
