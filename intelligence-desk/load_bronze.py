# Databricks notebook source
# MAGIC %md
# MAGIC # Intelligence Desk: load Bronze
# MAGIC Runs the data agents and adds new rows to `intelligence_raw`. Press **Run all** for all 9.
# MAGIC On a schedule, set the parameter `agents` to `auto`: the 4 market agents run every time, the 5 macro agents only
# MAGIC in the 07, 14 and 19 hours (London), because the US statistics office allows 25 free requests a day.

# COMMAND ----------

# MAGIC %pip install -q -r requirements.txt

# COMMAND ----------

dbutils.widgets.text("schema", "posaidon.bronze")
dbutils.widgets.text("agents", "all")      # all, auto, or one name such as news
dbutils.widgets.text("enable", "")         # paused sources to switch on, joined with +

# COMMAND ----------

from datetime import datetime
from zoneinfo import ZoneInfo

import run_agent

MARKET = ["market_sentiment", "news", "oil_energy", "market_regime"]
wanted = dbutils.widgets.get("agents").strip()
if wanted == "auto":
    macro_hour = datetime.now(ZoneInfo("Europe/London")).hour in (7, 14, 19)
    names = ["all"] if macro_hour else MARKET
else:
    names = [wanted]

options = ["--schema", dbutils.widgets.get("schema"), "--enable", dbutils.widgets.get("enable")]
failed = [n for n in names if run_agent.main(["--agent", n, *options])]
if failed:
    raise RuntimeError("An agent failed completely. The errors are printed above and kept in intelligence_runs.")

# COMMAND ----------

display(spark.sql(f"""SELECT agent, count(*) AS rows, max(ingested_at) AS last_new_row
                      FROM {dbutils.widgets.get("schema")}.intelligence_raw GROUP BY agent ORDER BY agent"""))
