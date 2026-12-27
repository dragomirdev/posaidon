# Databricks notebook source
"""
50_backtest.py – backtest a strategy version on the Gold history

Purpose
    Replays one strategy version over the Gold features of its own timeframe
    (for example posaidon.gold.features_1h) with rules.simulate(), the same rule engine the
    live desk uses. Logs the parameters and results to MLflow, writes the run
    and every simulated trade to the research schema, and marks a draft
    version as 'backtested', which makes it eligible for promotion.

Scope
    The backtest tests the rules only: the agents' votes are not replayed, so
    live results can be fewer trades than the backtest shows. Compare them
    trade by trade with research.backtest_trade.

Parameters (job widgets)
    strategy_id : strategy to test, for example gbpusd_ema_5_8_13
    version     : version to test
    days        : how many days of history to use, for example 400
"""
import json
from decimal import Decimal

import mlflow
from pyspark.sql import functions as F

import rules
import timeframes

CATALOG = "posaidon"
spark.conf.set("spark.sql.session.timeZone", "UTC")
strategy_id = dbutils.widgets.get("strategy_id")
version = int(dbutils.widgets.get("version"))
days = int(dbutils.widgets.get("days"))


# -----------------------------------------------------------------------------
# max_drawdown
# The worst fall from a peak in the running total of pips.
#
# Parameters
#   pips : the result of each trade, in order
#
# Returns
#   The largest peak-to-trough fall, in pips, as a positive Decimal.
# -----------------------------------------------------------------------------
def max_drawdown(pips) -> Decimal:
    total, peak, worst = Decimal("0"), Decimal("0"), Decimal("0")
    for p in pips:
        total += p
        peak = max(peak, total)
        worst = max(worst, peak - total)
    return worst


# ---- Load the version and the history ---------------------------------------
row = spark.sql(f"SELECT params, status FROM {CATALOG}.config.strategy_config "
                "WHERE strategy_id = :sid AND version = :v",
                args={"sid": strategy_id, "v": version}).first()
if row is None:
    raise ValueError(f"{strategy_id} version {version} is not registered")
params = json.loads(row["params"])

bars = [r.asDict() for r in (spark.table(timeframes.features_table(params["timeframe"]))
        .where(F.col("instrument") == params["instrument"])
        .where(F.col("bar_ts") >= F.date_sub(F.current_date(), days))
        .orderBy("bar_ts").collect())]

# ---- Simulate and measure -----------------------------------------------------
trades = rules.simulate(bars, params)
pips = [t["pips"] for t in trades]
net = sum(pips, Decimal("0"))
win_rate = Decimal(sum(1 for p in pips if p > 0)) / len(pips) if pips else Decimal("0")

with mlflow.start_run(run_name=f"{strategy_id}-v{version}") as run:
    mlflow.log_params({"strategy_id": strategy_id, "version": version, "days": days,
                       **{k: json.dumps(v) for k, v in params.items()}})
    mlflow.log_metrics({"net_pips": float(net), "max_drawdown_pips": float(max_drawdown(pips)),
                        "win_rate": float(win_rate), "trades": len(trades)})
    run_id = run.info.run_id

# ---- Record the run and its trades --------------------------------------------
spark.createDataFrame([{
    "run_id": run_id, "strategy_id": strategy_id, "version": version,
    "period_start": bars[0]["bar_ts"], "period_end": bars[-1]["bar_ts"],
    "net_pips": net, "max_drawdown": max_drawdown(pips),
    "win_rate": win_rate.quantize(Decimal("0.001")), "trades": len(trades),
}], "run_id string, strategy_id string, version int, period_start timestamp, "
    "period_end timestamp, net_pips decimal(10,1), max_drawdown decimal(10,1), "
    "win_rate decimal(4,3), trades int"
).write.mode("append").saveAsTable(f"{CATALOG}.research.backtest_run")

if trades:
    spark.createDataFrame(
        [{"run_id": run_id, "trade_no": n, **t} for n, t in enumerate(trades, 1)],
        "run_id string, trade_no int, entry_ts timestamp, exit_ts timestamp, side string, "
        "entry decimal(10,5), exit decimal(10,5), pips decimal(10,1), exit_reason string"
    ).write.mode("append").saveAsTable(f"{CATALOG}.research.backtest_trade")

# ---- A draft that has been backtested may now be promoted ----------------------
spark.sql(f"UPDATE {CATALOG}.config.strategy_config SET status = 'backtested' "
          "WHERE strategy_id = :sid AND version = :v AND status = 'draft'",
          args={"sid": strategy_id, "v": version})
print(f"{len(trades)} trades, {net} pips net, run {run_id}")
