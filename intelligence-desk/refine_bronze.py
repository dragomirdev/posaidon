# Databricks notebook source
# MAGIC %md
# MAGIC # Intelligence Desk: Bronze to Silver to Gold to Lakebase
# MAGIC Run it after every `load_bronze`. The strategies and the voting agents read the result and never touch Bronze.
# MAGIC 1. **Silver** `intelligence_facts`: new facts, cleaned and checked. Refused ones go to `intelligence_rejected` with the reason.
# MAGIC 2. **Gold** `agent_facts`: the lines each voting agent reads, with the changes worked out.
# MAGIC 3. **Prices** `silver.fx_bars_1h` and `gold.strategy_bars_1h`: checked GBP/USD hours for the strategies. The first run fetches 2 years.
# MAGIC 4. **Lakebase** `trading_live.agent_facts`: the live copy of Gold. Leave the 2 Lakebase boxes empty to skip this step.

# COMMAND ----------

# MAGIC %pip install -q -U databricks-sdk "psycopg[binary]"

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

dbutils.widgets.text("bronze", "posaidon.bronze")
dbutils.widgets.text("silver", "posaidon.silver")
dbutils.widgets.text("gold", "posaidon.gold")
dbutils.widgets.text("lakebase_host", "")
dbutils.widgets.text("lakebase_endpoint", "")

# COMMAND ----------

import sys
from datetime import datetime, timezone

from intelligence_desk import prices, refine

spark.conf.set("spark.sql.session.timeZone", "UTC")
schemas = [dbutils.widgets.get(x).strip() for x in ("bronze", "silver", "gold")]
now = datetime.now(timezone.utc)
done = refine.run(spark, *schemas, now)
print(f"{done['new']} new Bronze rows: {done['silver']} cleaned into Silver, {done['rejected']} refused {done['reasons'] or ''}")
print(f"{len(done['gold'])} lines in Gold")
print(prices.run(spark, *schemas, now))

# COMMAND ----------

if dbutils.widgets.get("lakebase_host").strip():
    sys.path.append("../src/desk")
    import lakebase

    lakebase.configure_from_widgets(dbutils)
    lakebase.enable_if_disabled()
    with lakebase.connect(autocommit=True) as conn:
        refine.to_lakebase(conn, done["gold"])
    print("copied to Lakebase: trading_live.agent_facts")
