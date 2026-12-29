# Databricks notebook source
# MAGIC %md
# MAGIC # Approve or decline a Learning lab draft
# MAGIC Only a human should run this. **approve** makes the draft trade on paper from the next hourly run: a changed strategy
# MAGIC replaces its earlier version, and a new one is added. **decline** closes the draft, or takes an approved one out again.
# MAGIC With an empty `draft_id` it only lists the drafts.

# COMMAND ----------

dbutils.widgets.text("desk", "posaidon.voting_desk")
dbutils.widgets.text("draft_id", "")
dbutils.widgets.dropdown("decision", "decline", ["decline", "approve"])

# COMMAND ----------

desk, draft = dbutils.widgets.get("desk"), dbutils.widgets.get("draft_id").strip()
if draft:
    if not spark.sql(f"SELECT 1 FROM {desk}.strategy_drafts WHERE draft_id = :d", args={"d": draft}).first():
        raise ValueError(f"There is no draft {draft}")
    spark.sql(f"INSERT INTO {desk}.draft_decisions (draft_id, at, decision, decided_by) VALUES (:d, current_timestamp(), :x, current_user())",
              args={"d": draft, "x": dbutils.widgets.get("decision")})
display(spark.sql(f"""
    SELECT d.draft_id, d.created_at, d.agent, d.strategy, d.version, d.reason, d.status, d.why,
           c.trades AS new_price_trades, c.avg_r AS new_price_avg_r, h.decision
    FROM {desk}.strategy_drafts d
    LEFT JOIN (SELECT * FROM {desk}.draft_checks QUALIFY row_number() OVER (PARTITION BY draft_id ORDER BY at DESC) = 1) c USING (draft_id)
    LEFT JOIN (SELECT * FROM {desk}.draft_decisions QUALIFY row_number() OVER (PARTITION BY draft_id ORDER BY at DESC) = 1) h USING (draft_id)
    ORDER BY d.created_at DESC"""))
