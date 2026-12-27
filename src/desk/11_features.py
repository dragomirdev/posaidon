# Databricks notebook source
"""
11_features.py – Silver bars to Gold features

Purpose
    Second task of the desk job. Calculates EMA 5/8/13, ATR 14, ADX 14 and the
    session flag with indicators.py and adds the new bars to the timeframe's
    Gold table, for example posaidon.gold.features_1h. The next task syncs
    them to the Lakebase table features_live.

How it stays consistent
    - Only complete bars are used.
    - Each run recalculates over a look-back of 400 bars, so the exponential
      averages have settled before the new bars.
    - Rows already in Gold are never changed: what the desk saw at 15:05
      stays exactly what it saw. On the first run, the whole history is
      calculated in one pass.

Parameters (job widgets)
    timeframe : the desk's timeframe: 5m, 15m, 1h, 4h or 1d
"""
import pandas as pd
from pyspark.sql import functions as F

import timeframes
from indicators import add_features

TIMEFRAME = timeframes.check(dbutils.widgets.get("timeframe"))
BARS_TABLE = timeframes.bars_table(TIMEFRAME)
FEATURES_TABLE = timeframes.features_table(TIMEFRAME)
LOOKBACK_BARS = 400
spark.conf.set("spark.sql.session.timeZone", "UTC")

FEATURE_SCHEMA = ("instrument string, bar_ts timestamp, open double, high double, low double, "
                  "close double, ema_5 double, ema_8 double, ema_13 double, atr_14 double, "
                  "adx_14 double, plus_di double, minus_di double, session_flag boolean")


# -----------------------------------------------------------------------------
# features_for_instrument
# Calculates the features for one instrument's bars. Runs on the workers
# through applyInPandas, once per instrument.
#
# Parameters
#   pdf : pandas DataFrame with one instrument's bars (instrument, bar_ts,
#         open, high, low, close)
#
# Returns
#   The same bars with every feature column, in FEATURE_SCHEMA order.
# -----------------------------------------------------------------------------
def features_for_instrument(pdf: pd.DataFrame) -> pd.DataFrame:
    pdf["bar_ts"] = pd.to_datetime(pdf["bar_ts"], utc=True)
    out = add_features(pdf, TIMEFRAME)
    out["bar_ts"] = out["bar_ts"].dt.tz_localize(None)       # Spark expects naive UTC
    return out[[c.split()[0] for c in FEATURE_SCHEMA.split(", ")]]


# ---- Which bars are new? ----------------------------------------------------
last_gold = spark.table(FEATURES_TABLE).agg(F.max("bar_ts")).first()[0]
bars = (spark.table(BARS_TABLE).where("is_complete")
        .select("instrument", "bar_ts", "open", "high", "low", "close"))

if last_gold is not None:
    # the look-back window before the newest Gold bar, plus everything after it
    window_start = (bars.where(F.col("bar_ts") <= F.lit(last_gold))
                    .orderBy(F.col("bar_ts").desc()).limit(LOOKBACK_BARS)
                    .agg(F.min("bar_ts")).first()[0])
    bars = bars.where(F.col("bar_ts") >= F.lit(window_start))

# ---- Calculate and add only the new rows ------------------------------------
features = (bars.groupBy("instrument").applyInPandas(features_for_instrument, FEATURE_SCHEMA)
    .select("instrument", "bar_ts",
            *[F.col(c).cast("decimal(10,5)").alias(c) for c in ("open", "high", "low", "close")],
            "ema_5", "ema_8", "ema_13", "atr_14", "adx_14", "plus_di", "minus_di", "session_flag"))
if last_gold is not None:
    features = features.where(F.col("bar_ts") > F.lit(last_gold))

features.createOrReplaceTempView("new_features")
spark.sql(f"""
    MERGE INTO {FEATURES_TABLE} t
    USING new_features s
    ON t.instrument = s.instrument AND t.bar_ts = s.bar_ts
    WHEN NOT MATCHED THEN INSERT *
""")
