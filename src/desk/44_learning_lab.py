# Databricks notebook source
"""
44_learning_lab.py – the 5 Learning lab agents, once a night

Purpose
    Runs last in the nightly job, after 43_adjust_weights.py.
      1. Post-Trade Analyst : reads the scored votes and closed paper trades and writes a lesson.
      2. Algorithm Improver : suggests one changed number in one strategy.
      3. Strategy Scout     : describes one new strategy.
      4. Backtester         : plain code. Tests both drafts on past prices, and earlier drafts on new prices.
      5. Reporter           : writes the day's summary.
    The code is in voting-desk/learning_lab. Everything it writes is a draft. A draft trades on paper only after a
    human approves it in voting-desk/approve_draft.

Compute
    At most 4 questions to an AI model (8 if every answer needs a correction) and a few back-tests, in one session.
    A second run on the same day writes no second draft.

Where the results go
    strategy_drafts, draft_checks, draft_decisions and lab_notes in the voting desk's schema.

Parameters (job widgets)
    desk  : schema of the voting desk's tables
    since : UTC time; earlier decisions and trades are ignored, e.g. your own tests
    gold  : schema of strategy_bars_1h, the prices the strategies use
"""
# COMMAND ----------
import sys

sys.path.append("../../voting-desk")
dbutils.widgets.text("desk", "posaidon.voting_desk")
dbutils.widgets.text("since", "2026-01-01 00:00:00")
dbutils.widgets.text("gold", "posaidon.gold")
DESK, SINCE = dbutils.widgets.get("desk").strip(), dbutils.widgets.get("since").strip()
spark.conf.set("spark.sql.session.timeZone", "UTC")
if not spark.catalog.tableExists(f"{DESK}.decisions"):
    dbutils.notebook.exit(f"no voting desk in {DESK}: nothing to do")

# COMMAND ----------
from databricks.sdk import WorkspaceClient

from learning_lab.night import night
from strategy_desk.bars import from_gold
from voting_desk.llm import DatabricksModel


class SparkStore:
    """The same `sql` as voting_desk.store.SqlStore, in this session, so no SQL warehouse has to stay awake."""
    desk, gold = DESK, dbutils.widgets.get("gold").strip()

    def sql(self, statement, **params):
        return [list(r) for r in spark.sql(statement, args=params).collect()]


report = night(SparkStore(), DatabricksModel(WorkspaceClient()), from_gold(SparkStore()), SINCE)
print("\n" + report)
dbutils.notebook.exit(report)
